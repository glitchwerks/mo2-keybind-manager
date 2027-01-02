#include "passive_capture.h"
#include "registration_hooks.h"
#include "registration_snapshot.h"
#include "control_map_snapshot.h"
#include "native_listener_snapshot.h"
#include "input_query_hooks.h"
#include "engine_task_identity.h"

#include <RE/Skyrim.h>
#include <Windows.h>

#include <algorithm>
#include <atomic>
#include <chrono>
#include <condition_variable>
#include <filesystem>
#include <fstream>
#include <limits>
#include <memory>
#include <random>
#include <sstream>
#include <stdexcept>
#include <thread>

namespace PassiveCapture
{
    namespace {
        const std::filesystem::path directory = "Data/SKSE/Plugins/KeybindDiscovery";
        std::unique_ptr<Lifecycle> lifecycle;
        std::mutex publicationBoundary;
        std::string skseVersion;
        bool compatible = false;

        // SKSE 2.0.20 Hooks_SaveLoad.cpp:120-125 sends NewGame only AFTER
        // NewGame_Internal. Until main-thread confinement of that game
        // operation is independently verified, its notification and our own
        // boundary guard cannot rule out an off-thread VM reset during reads.
        // The controlled existing-save experiment confines engine snapshots
        // to verified SKSE tasks with a stable Main window identity, bounded
        // repeated reads and the static dispatcher lock. VM
        // recipient resolution remains gated. The worker reads only copied
        // engine observations and the separately locked SKSE registries.

        std::optional<Request> ReadRequest()
        {
            const auto path = directory / "passive-request.txt";
            if (!std::filesystem::is_regular_file(path) || std::filesystem::file_size(path) > 100000) {
                return std::nullopt;
            }
            std::ifstream input(path, std::ios::binary);
            std::string contents(100001, '\0');
            input.read(contents.data(), static_cast<std::streamsize>(contents.size()));
            if (input.bad() || input.gcount() > 100000) return std::nullopt;
            contents.resize(static_cast<std::size_t>(input.gcount()));
            std::istringstream bounded(contents);
            return ParseRequest(bounded);
        }

        bool Matches(const Request& request, const SKSE::MessagingInterface::Message& message)
        {
            if (!message.data || message.dataLen == 0 || message.dataLen > 512) {
                return false;
            }
            std::string_view name(static_cast<const char*>(message.data), message.dataLen);
            if (const auto nul = name.find('\0'); nul != name.npos) {
                name = name.substr(0, nul);
            }
            return name == request.save || std::filesystem::path(name).stem().string() == request.save;
        }

        // Copy only bounded interned VM text. A longer name is deliberately
        // unresolved rather than joined to a truncated identity.
        std::optional<std::string> CopyText(const char* text)
        {
            if (!text) {
                return std::nullopt;
            }
            const auto length = strnlen_s(text, 257);
            if (!length || length > 256) {
                return std::nullopt;
            }
            return std::string(text, length);
        }

        [[maybe_unused]] Capability SnapshotRecipients(Session& active)
        {
            auto* vm = RE::BSScript::Internal::VirtualMachine::GetSingleton();
            const auto* serialization = SKSE::GetSerializationInterface();
            if (!vm || !serialization) {
                return {"recipient_snapshot", "unavailable", "Papyrus VM or SKSE serialization missing"};
            }
            bool partial = false;
            for (const auto saved : active.CurrentRequest()->handles) {
                if (active.Events().size() >= maxEvents) {
                    partial = true;
                    break;
                }
                Event row{Kind::recipient, Operation::resolve};
                row.savedHandle = saved;
                RE::VMHandle current{};
                if (!serialization->ResolveHandle(saved, current)) {
                    row.detail = "unresolved_handle";
                    if (!active.Publish(active.Generation(), row)) partial = true;
                    continue;
                }
                row.receiver = current;
                std::set<std::string> scripts;
                bool incomplete = false;
                // Existing lab resolver uses this lock on the same VM map.
                // Copy names while held, then publish outside the VM lock.
                {
                    RE::BSSpinLockGuard lock(vm->attachedScriptsLock);
                    auto found = vm->attachedScripts.find(current);
                    if (found != vm->attachedScripts.end()) {
                        std::size_t inspected{};
                        for (const auto& object : found->second) {
                            if (++inspected > 128) {
                                incomplete = true;
                                break;
                            }
                            if (object && object->IsValid()) {
                                const auto* type = object->GetTypeInfo();
                                auto name = type ? CopyText(type->GetName()) : std::nullopt;
                                if (name) scripts.insert(std::move(*name));
                                else incomplete = true;
                            }
                        }
                    }
                }
                partial = partial || incomplete;
                if (scripts.empty()) {
                    row.detail = incomplete ? "incomplete_script_inventory" : "no_attached_script";
                    if (!active.Publish(active.Generation(), row)) partial = true;
                }
                for (const auto& script : scripts) {
                    row.attachedScript = script;
                    if (!active.Publish(active.Generation(), row)) partial = true;
                }
            }
            return {"recipient_snapshot", partial ? "partial" : "observed",
                "Requested saved handles resolved to attached script hints; caller/registration ownership unverified"};
        }

        struct EngineSnapshot
        {
            std::uint64_t generation{};
            bool refreshQueued{};
            std::vector<Event> rows;
            Capability controls{"control_map_raw", "unavailable", "Waiting for verified engine task"};
            Capability listeners{"native_listener_snapshot", "unavailable", "Waiting for verified engine task"};
        };

        std::mutex engineSnapshotMutex;
        EngineSnapshot engineSnapshot;

        void ScheduleIfCurrent(std::uint64_t generation);

        std::optional<EngineTaskIdentity> GameTaskIdentity(std::string* failure = nullptr)
        {
            // Exact 1.5.97 installed Address Library ID 516943 -> RVA 0x02F26BF8.
            // Hooks_Threads.cpp dispatches queued tasks from the engine update
            // callsites; LoadGame_Hook notification can run on a different thread.
            if (failure) *failure = "Exact game task runtime or Main layout unavailable";
            if (!RegistrationHooks::VerifiedModule() || REL::Module::get().version() != REL::Version{1, 5, 97, 0})
                return std::nullopt;
            static_assert(offsetof(RE::Main, quitGame) == 0x10);
            static_assert(offsetof(RE::Main, wnd) == 0x18);
            static_assert(offsetof(RE::Main, threadID) == 0x28);
            const auto module = reinterpret_cast<std::uintptr_t>(GetModuleHandleW(nullptr));
            const REL::Relocation<std::uintptr_t> singleton{RE::Offset::Main::Singleton};
            const REL::Relocation<std::uintptr_t> primaryTable{RE::VTABLE_Main[0]};
            const REL::Relocation<std::uintptr_t> secondaryTable{RE::VTABLE_Main[1]};
            if (!module || singleton.address() != module + 0x02F26BF8 ||
                primaryTable.address() != module + 0x164C650 || secondaryTable.address() != module + 0x164C668)
                return std::nullopt;
            const auto read = [](std::uintptr_t address, void* destination, std::size_t size) {
                SIZE_T copied{};
                return address && ReadProcessMemory(GetCurrentProcess(), reinterpret_cast<const void*>(address),
                    destination, size, &copied) && copied == size;
            };
            EngineTaskIdentity first, after;
            const auto sample = [&](EngineTaskIdentity& value) {
                std::array<std::uintptr_t, 2> tables{};
                return read(singleton.address(), &value.main, sizeof(value.main)) && value.main &&
                    value.main <= (std::numeric_limits<std::uintptr_t>::max)() - 0x28 &&
                    read(value.main, tables.data(), sizeof(tables)) &&
                    tables[0] == primaryTable.address() && tables[1] == secondaryTable.address() &&
                    read(value.main + 0x10, value.flags.data(), value.flags.size()) &&
                    read(value.main + 0x18, &value.window, sizeof(value.window)) &&
                    read(value.main + 0x28, &value.thread, sizeof(value.thread));
            };
            if (!sample(first)) return std::nullopt;
            DWORD process{};
            const auto windowThread = GetWindowThreadProcessId(reinterpret_cast<HWND>(first.window), &process);
            const auto thread = GetCurrentThreadId();
            const auto self = GetCurrentProcessId();
            if (!first.MatchesGameWindow(thread, windowThread, self, process) || !sample(after) ||
                !first.SameIdentity(after) || !after.MatchesGameWindow(thread, windowThread, self, process)) {
                if (failure) *failure = "Main identity gate mismatch: task=" + std::to_string(thread) +
                    "; stored=" + std::to_string(first.thread) + "; window=" + std::to_string(windowThread) +
                    "; window_process_matches=" + (self == process ? "true" : "false") +
                    "; transition_flags=" + std::to_string(first.flags[0]) + std::to_string(first.flags[1]) +
                    std::to_string(first.flags[2]) + std::to_string(first.flags[5]);
                return std::nullopt;
            }
            return after;
        }

        void CaptureEngineSnapshot(std::uint64_t generation) noexcept
        {
            try {
                auto session = lifecycle->Snapshot(generation);
                if (!session || !session->Loaded()) return;
                EngineSnapshot result;
                result.generation = generation;
                const auto thread = GameTaskIdentity(&result.controls.detail);
                if (!thread) {
                    result.listeners.detail = result.controls.detail;
                } else {
                    // The native modules never retain borrowed engine pointers.
                    // An independent failure in one snapshot cannot suppress the other.
                    try {
                        result.controls = ControlMapSnapshot::Capture(*session);
                    } catch (...) {
                        result.controls.detail = "Engine control-map snapshot failed";
                    }
                    const auto between = GameTaskIdentity();
                    if (!lifecycle->IsCurrent(generation) || !between || !thread->SameIdentity(*between)) return;
                    try {
                        result.listeners = NativeListenerSnapshot::Capture(*session);
                    } catch (...) {
                        result.listeners.detail = "Native listener snapshot failed";
                    }
                    const auto after = GameTaskIdentity();
                    if (!lifecycle->IsCurrent(generation) || !after || !thread->SameIdentity(*after)) return;
                    for (const auto& row : session->Events()) {
                        if ((row.event.kind == Kind::control_map && result.controls.status != "unavailable") ||
                            (row.event.kind == Kind::native_listener && result.listeners.status != "unavailable")) {
                            result.rows.push_back(row.event);
                        }
                    }
                }
                if (!lifecycle->IsCurrent(generation)) return;
                {
                    std::lock_guard lock(engineSnapshotMutex);
                    if (engineSnapshot.generation != generation) return;
                    result.refreshQueued = engineSnapshot.refreshQueued;
                    engineSnapshot = std::move(result);
                }
                ScheduleIfCurrent(generation);
            } catch (...) {
                SKSE::log::error("Passive engine snapshot task failed");
            }
        }

        void QueueEngineSnapshot(std::uint64_t generation, bool refresh)
        {
            if (!lifecycle->IsCurrent(generation)) return;
            const auto* tasks = SKSE::GetTaskInterface();
            {
                std::lock_guard lock(engineSnapshotMutex);
                if (engineSnapshot.generation > generation) return;
                if (engineSnapshot.generation != generation) {
                    engineSnapshot = EngineSnapshot{};
                    engineSnapshot.generation = generation;
                }
                if (refresh) {
                    if (engineSnapshot.refreshQueued) return;
                    engineSnapshot.refreshQueued = true;
                }
                if (!tasks) {
                    engineSnapshot.controls.detail = "SKSE task interface unavailable";
                    engineSnapshot.listeners.detail = engineSnapshot.controls.detail;
                    return;
                }
                if (!RegistrationHooks::VerifiedModule()) {
                    engineSnapshot.controls.detail = "Unvalidated SKSE release module";
                    engineSnapshot.listeners.detail = engineSnapshot.controls.detail;
                    return;
                }
            }
            tasks->AddTask([generation] { CaptureEngineSnapshot(generation); });
        }

        void AppendEngineSnapshot(Session& session, std::vector<Capability>& capabilities)
        {
            EngineSnapshot result;
            {
                std::lock_guard lock(engineSnapshotMutex);
                if (engineSnapshot.generation == session.Generation() && session.Loaded()) {
                    result = engineSnapshot;
                }
            }
            if (!session.Loaded()) {
                result.controls.detail = "Save load failed";
                result.listeners.detail = result.controls.detail;
            }
            for (const auto& row : result.rows) {
                auto& capability = row.kind == Kind::control_map ? result.controls : result.listeners;
                if (session.Events().size() >= maxEvents || !session.Publish(session.Generation(), row)) {
                    capability.status = "partial";
                    if (!capability.detail.ends_with("; report capacity or text bound")) {
                        capability.detail += "; report capacity or text bound";
                    }
                }
            }
            capabilities.push_back(std::move(result.controls));
            capabilities.push_back(std::move(result.listeners));
        }

        void WriteReport(const Session& active, const std::vector<Capability>& capabilities)
        {
            std::ostringstream serialized;
            WriteJson(serialized, active, "1.5.97", skseVersion, capabilities);
            auto data = serialized.str();
            if (data.size() > maxReportBytes) {
                throw std::runtime_error("passive report exceeded byte limit");
            }
            const auto path = directory / "passive-runtime.json";
            const auto temporary = directory / ("passive-" + active.Id() + "-" +
                std::to_string(active.Generation()) + ".tmp");
            std::ofstream output(temporary, std::ios::binary | std::ios::trunc);
            output.exceptions(std::ios::badbit | std::ios::failbit);
            output.write(data.data(), static_cast<std::streamsize>(data.size()));
            output.close();
            // Serialize the individual atomic replacements, not lifecycle or
            // VM activity. An old generation cannot replace a newer report.
            std::lock_guard publication(publicationBoundary);
            if (!lifecycle->IsCurrent(active.Generation())) {
                std::filesystem::remove(temporary);
                return;
            }
            if (!MoveFileExW(temporary.c_str(), path.c_str(), MOVEFILE_REPLACE_EXISTING | MOVEFILE_WRITE_THROUGH)) {
                throw std::runtime_error("could not atomically replace passive report");
            }
        }

        void Collect(std::uint64_t generation, std::optional<std::uint64_t> ageMilliseconds)
        {
            auto session = lifecycle->Snapshot(generation);
            if (!session) return;
            const auto hooks = RegistrationHooks::Snapshot();
            const auto descriptors = std::count_if(session->Events().begin(), session->Events().end(), [](const auto& row) {
                return row.event.kind == Kind::native_descriptor &&
                    row.event.detail == "metadata_matches_expected; callback verified";
            });
            const auto hasDescriptors = std::any_of(session->Events().begin(), session->Events().end(), [](const auto& row) {
                return row.event.kind == Kind::native_descriptor;
            });
            const std::string unavailableReason = !session->Loaded() ? "Save load failed" :
                !compatible ? "Unvalidated SKSE version" :
                "NewGame notification follows engine reset; main-thread confinement unverified";
            const auto hookStatus = !session->Loaded() || !hooks.installed ? "unavailable" :
                hooks.installed == 18 && session->Dropped() == 0 ? "observed" : "partial";
            std::vector<Capability> caps{
                {"registration_hook", hookStatus, !session->Loaded() ? "Save load failed" : hooks.detail},
                {"passive_mcm", "unavailable", "Natural page-buffer observation pending"},
                {"registration_descriptors", descriptors == 18 ? "observed" : hasDescriptors ? "partial" : "unavailable",
                    session->Loaded() ? hooks.detail : "Save load failed"},
                {"recipient_snapshot", "unavailable", unavailableReason},
            };
            // The static registry locks protect this copy independently of
            // VM reset. No VM or engine pointers are dereferenced by it.
            if (!lifecycle->IsCurrent(generation)) return;
            caps.push_back(RegistrySnapshot::Capture(*session, ageMilliseconds));
            if (session->Loaded() && ageMilliseconds && *ageMilliseconds >= 20000) {
                QueueEngineSnapshot(generation, true);
            }
            AppendEngineSnapshot(*session, caps);
            const auto queryRows = std::count_if(session->Events().begin(), session->Events().end(), [](const auto& row) {
                return row.event.kind == Kind::input_query;
            });
            caps.push_back(session->Loaded() ? InputQueryHooks::Snapshot(queryRows) :
                Capability{"input_query", "unavailable", "Save load failed"});
            if (session->Dropped()) {
                for (auto& capability : caps) {
                    if ((capability.name == "registration_hook" || capability.name == "input_query") &&
                        capability.status == "observed") capability.status = "partial";
                }
            }
            // Discard a superseded generation, including its registry rows.
            if (!lifecycle->IsCurrent(generation)) return;
            WriteReport(*session, caps);
            SKSE::log::info("Passive keybind observation: {} records, {} dropped", session->Events().size(), session->Dropped());
        }

        class ReportWorker
        {
        public:
            void Begin(std::uint64_t generation, bool loaded)
            {
                {
                    std::lock_guard lock(mutex_);
                    refresh_.Begin(generation, RefreshSchedule::Clock::now(), loaded);
                    if (!pending_ || generation > *pending_) pending_ = generation;
                }
                wake_.notify_one();
            }

            void Request(std::uint64_t generation)
            {
                {
                    std::lock_guard lock(mutex_);
                    if (!pending_ || generation > *pending_) pending_ = generation;
                }
                wake_.notify_one();
            }

            void Run() noexcept
            {
                for (;;) {
                    std::uint64_t generation;
                    std::optional<std::uint64_t> ageMilliseconds;
                    {
                        std::unique_lock lock(mutex_);
                        for (;;) {
                            if (pending_) {
                                // Coalesce calls for one second, with a
                                // fixed deadline during a burst of callbacks.
                                wake_.wait_for(lock, std::chrono::seconds(1), [] { return false; });
                                generation = *pending_;
                                pending_.reset();
                                if (auto due = refresh_.TakeDue(RefreshSchedule::Clock::now()); due && *due > generation) {
                                    generation = *due;
                                }
                                break;
                            }
                            if (auto due = refresh_.TakeDue(RefreshSchedule::Clock::now())) {
                                generation = *due;
                                break;
                            }
                            if (auto deadline = refresh_.Next()) wake_.wait_until(lock, *deadline);
                            else wake_.wait(lock);
                        }
                        ageMilliseconds = refresh_.Age(generation, RefreshSchedule::Clock::now());
                    }
                    try {
                        Collect(generation, ageMilliseconds);
                    } catch (const std::exception& error) {
                        SKSE::log::error("Passive keybind report: {}", error.what());
                    }
                }
            }

        private:
            std::mutex mutex_;
            std::condition_variable wake_;
            std::optional<std::uint64_t> pending_;
            RefreshSchedule refresh_;
        };

        std::atomic<ReportWorker*> worker{};
        std::mutex startWorkerMutex;

        ReportWorker* StartWorker()
        {
            std::lock_guard lock(startWorkerMutex);
            if (auto* active = worker.load(std::memory_order_acquire)) return active;
            // SKSE keeps successfully loaded plugins resident. Pin this
            // explicitly before starting a process-lifetime worker, so
            // its code cannot be unloaded while an OS thread is waiting.
            HMODULE module{};
            if (!GetModuleHandleExW(GET_MODULE_HANDLE_EX_FLAG_FROM_ADDRESS | GET_MODULE_HANDLE_EX_FLAG_PIN,
                reinterpret_cast<LPCWSTR>(&StartWorker), &module)) {
                throw std::runtime_error("could not pin passive report worker module");
            }
            auto owned = std::make_unique<ReportWorker>();
            auto* active = owned.get();
            std::thread thread([active] { active->Run(); });
            thread.detach();
            worker.store(owned.release(), std::memory_order_release);
            return active;
        }

        void ScheduleIfCurrent(std::uint64_t generation)
        {
            if (auto* active = worker.load(std::memory_order_acquire);
                active && lifecycle->IsCurrent(generation)) {
                active->Request(generation);
            }
        }
    }

    void Initialize(const SKSE::LoadInterface& skse) noexcept
    {
        try {
            const auto version = skse.SKSEVersion();
            skseVersion = std::to_string((version >> 24) & 0xFF) + '.' +
                std::to_string((version >> 16) & 0xFF) + '.' + std::to_string((version >> 4) & 0xFFF);
            compatible = version == 0x02000140; // SKSE packed version 2.0.20.0
            std::random_device random;
            std::ostringstream id;
            for (int i = 0; i < 4; ++i) id << std::hex << std::setw(8) << std::setfill('0') << random();
            lifecycle = std::make_unique<Lifecycle>(id.str());
            RegistrationHooks::Initialize(skse, ReadRequest().has_value());
        } catch (const std::exception& error) {
            SKSE::log::error("Passive keybind discovery unavailable: {}", error.what());
        }
    }

    std::optional<Invocation> BeginInvocation() noexcept
    {
        try {
            if (lifecycle) return lifecycle->BeginInvocation();
        } catch (...) {
        }
        return std::nullopt;
    }

    void PublishInvocation(const Invocation& invocation, Event event) noexcept
    {
        try {
            lifecycle->PublishInvocation(invocation, std::move(event));
            ScheduleIfCurrent(invocation.generation);
        } catch (...) {
            DropInvocation(invocation);
        }
    }

    void DropInvocation(const Invocation& invocation) noexcept
    {
        try {
            lifecycle->DropInvocation(invocation);
            ScheduleIfCurrent(invocation.generation);
        } catch (...) {
        }
    }

    bool OnMessage(SKSE::MessagingInterface::Message* message) noexcept
    {
        if (!message) return false;
        if (!lifecycle) return true;
        try {
            switch (message->type) {
            case SKSE::MessagingInterface::kPreLoadGame: {
                // Reserve a generation before any file I/O, suppressing lab
                // dispatch until explicit absence of a passive file is known.
                const auto generation = [&]() {
                    std::lock_guard publication(publicationBoundary);
                    const auto next = lifecycle->BeginLoad();
                    InputQueryHooks::BeginLoad(next);
                    return next;
                }();
                const auto path = directory / "passive-request.txt";
                const bool present = std::filesystem::symlink_status(path).type() !=
                    std::filesystem::file_type::not_found;
                auto request = present ? ReadRequest() : std::nullopt;
                if (request && !Matches(*request, *message)) request.reset();
                if (!lifecycle->SelectRequest(generation, present, std::move(request))) return true;
                return present || lifecycle->SuppressMcm();
            }
            case SKSE::MessagingInterface::kNewGame: {
                std::lock_guard publication(publicationBoundary);
                InputQueryHooks::BeginLoad(lifecycle->BeginLoad());
                return true;
            }
            case SKSE::MessagingInterface::kPostLoadGame: {
                // Metadata was copied at SDK registration time; append
                // it atomically with marking the selected load successful.
                const auto hooks = message->data ? RegistrationHooks::Snapshot() : RegistrationHooks::Inventory{};
                const auto load = lifecycle->FinishLoad(message->data != nullptr, GetCurrentThreadId(), hooks.descriptors);
                if (load.generation) {
                    const auto generation = *load.generation;
                    StartWorker()->Begin(generation, message->data != nullptr);
                    if (message->data) QueueEngineSnapshot(generation, false);
                }
                return load.suppressMcm;
            }
            default:
                break;
            }
        } catch (const std::exception& error) {
            SKSE::log::error("Passive keybind discovery: {}", error.what());
            return true;
        }
        return false;
    }
}
