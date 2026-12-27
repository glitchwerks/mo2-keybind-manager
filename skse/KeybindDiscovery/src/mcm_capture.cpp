#include "mcm_capture.h"
#include "mcm_protocol.h"

#include <RE/Skyrim.h>

#include <algorithm>
#include <atomic>
#include <chrono>
#include <filesystem>
#include <fstream>
#include <memory>
#include <set>
#include <thread>

namespace McmCapture
{
    namespace
    {
        using Object = RE::BSScript::Object;
        using ObjPtr = RE::BSTSmartPointer<Object>;
        using ArrayPtr = RE::BSTSmartPointer<RE::BSScript::Array>;
        using Clock = std::chrono::steady_clock;
        using namespace std::chrono_literals;

        const std::filesystem::path directory = "Data/SKSE/Plugins/KeybindDiscovery";
        constexpr std::size_t maxMenus = 4096;
        constexpr std::size_t maxPages = 512;
        constexpr std::size_t maxSlots = 4096;
        constexpr std::size_t maxOptions = 65536;
        constexpr std::size_t maxTotalPages = 8192;
        constexpr std::size_t maxText = 4096;
        constexpr std::size_t maxReportText = 1024 * 1024;
        constexpr auto initialWait = 15s;
        constexpr auto readinessTimeout = 60s;
        constexpr auto quietPeriod = 15s;
        constexpr auto callTimeout = 20s;
        constexpr auto overallTimeout = 15min;

        std::optional<Request> pending;
        std::set<std::string> consumedRequests;
        bool unsafeAfterAbort = false;

        // Only the main game thread owns these VM references and scan state.
        // Watchdog/callback threads hold independent atomic signals only.
        struct Signal
        {
            std::atomic_bool stopped = false;
            std::atomic_bool queued = false;
        };

        class Completion final : public RE::BSScript::IStackCallbackFunctor
        {
        public:
            explicit Completion(std::shared_ptr<std::atomic_bool> result) :
                result_(std::move(result))
            {}
            void operator()(RE::BSScript::Variable) override
            {
                result_->store(true);
            }
            void SetObject(const ObjPtr&) override {}

        private:
            std::shared_ptr<std::atomic_bool> result_;
        };

        struct Registry
        {
            ObjPtr manager;
            bool consistent = false;
            std::size_t textBytes = 0;
            std::vector<ObjPtr> objects;
            std::vector<Menu> menus;
        };

        enum class Phase
        {
            readiness,
            open,
            page,
            close
        };

        struct Scan
        {
            explicit Scan(Request value) : request(std::move(value)) {}
            Request request;
            std::shared_ptr<Signal> signal = std::make_shared<Signal>();
            Clock::time_point started = Clock::now();
            Clock::time_point nextProbe = started + initialWait;
            Clock::time_point deadline{};
            Registry registry;
            bool registryReady = false;
            Clock::time_point stableSince{};
            std::string readinessDetail = "MCM registry unavailable";
            std::size_t menuIndex = 0;
            std::size_t pageIndex = 0;
            std::size_t totalPages = 0;
            std::size_t totalOptions = 0;
            std::size_t textBytes = 0;
            Phase phase = Phase::readiness;
            std::shared_ptr<std::atomic_bool> completed;
        };

        std::unique_ptr<Scan> active;

        std::string CheckedText(std::string_view value)
        {
            if (value.size() > maxText) {
                throw std::runtime_error("Papyrus string exceeds capture limit");
            }
            return std::string(value);
        }

        std::string Text(const RE::BSScript::Variable* value)
        {
            if (!value || !value->IsString()) {
                throw std::runtime_error("Missing or invalid Papyrus string");
            }
            return CheckedText(value->GetString());
        }

        ArrayPtr GetArray(const RE::BSScript::Variable* value)
        {
            if (!value || !value->IsArray()) {
                return {};
            }
            return value->GetArray();
        }

        ArrayPtr Buffer(const ObjPtr& object, const char* name)
        {
            return GetArray(object->GetVariable(name));
        }

        bool IsScript(const Object& object, const char* name)
        {
            const RE::BSFixedString target(name);
            for (auto* type = object.GetTypeInfo(); type; type = type->GetParent()) {
                if (target == type->GetName()) {
                    return true;
                }
            }
            return false;
        }

        // Registration is authoritative. Attached scripts are searched only to
        // locate the manager; inheriting SKI_ConfigBase alone is not registration.
        Registry ReadRegistry()
        {
            auto* vm = RE::BSScript::Internal::VirtualMachine::GetSingleton();
            if (!vm) {
                throw std::runtime_error("Papyrus VM unavailable");
            }
            Registry result;
            {
                RE::BSSpinLockGuard lock(vm->attachedScriptsLock);
                for (const auto& entry : vm->attachedScripts) {
                    for (const auto& attached : entry.second) {
                        if (!attached || !attached->IsValid() ||
                            !IsScript(*attached, "SKI_ConfigManager")) {
                            continue;
                        }
                        if (result.manager && result.manager.get() != attached.get()) {
                            throw std::runtime_error("Multiple attached MCM config managers");
                        }
                        result.manager = ObjPtr(attached.get());
                    }
                }
            }
            if (!result.manager) {
                throw std::runtime_error("No attached MCM config manager");
            }
            auto configs = Buffer(result.manager, "_modConfigs");
            auto names = Buffer(result.manager, "_modNames");
            if (!configs || !names || configs->size() != names->size() ||
                configs->empty() || configs->size() > maxMenus) {
                throw std::runtime_error("MCM registration arrays missing, mismatched, or exceed limit");
            }
            const auto* count = result.manager->GetVariable("_configCount");
            if (!count || !count->IsInt() || result.manager->currentState == RE::BSFixedString("BUSY")) {
                throw std::runtime_error("MCM manager is updating or registration count unavailable");
            }
            int occupied = 0;
            std::set<Object*> seen;
            for (RE::BSScript::Array::size_type index = 0; index < configs->size(); ++index) {
                const auto& entry = (*configs)[index];
                auto name = Text(&(*names)[index]);
                ObjPtr object = entry.IsObject() ? entry.GetObject() : ObjPtr{};
                if (!object && name.empty()) {
                    continue;
                }
                if (object) {
                    ++occupied;
                }
                Menu menu;
                menu.registryIndex = static_cast<int>(index);
                menu.name = std::move(name);
                if (!object || !object->IsValid() || !IsScript(*object, "SKI_ConfigBase")) {
                    menu.status = "error";
                    menu.detail = "Registered slot has no valid SKI_ConfigBase object";
                } else {
                    menu.script = CheckedText(object->GetTypeInfo()->GetName());
                    if (menu.name.empty()) {
                        menu.name = Text(object->GetProperty("ModName"));
                    }
                    if (!seen.insert(object.get()).second) {
                        menu.status = "error";
                        menu.detail = "Duplicate registered MCM object";
                    }
                    auto* form = static_cast<RE::TESQuest*>(
                        object->Resolve(static_cast<RE::VMTypeID>(RE::FormType::Quest)));
                    if (form) {
                        menu.form = form->GetFormID();
                        if (const auto* file = form->GetFile(0)) {
                            menu.plugin = CheckedText(file->GetFilename());
                        }
                    }
                }
                result.textBytes += menu.name.size() + menu.script.size() + (menu.plugin ? menu.plugin->size() : 0);
                if (result.textBytes > maxReportText) {
                    throw std::runtime_error("MCM registry text exceeds capture limit");
                }
                result.objects.push_back(std::move(object));
                result.menus.push_back(std::move(menu));
            }
            result.consistent = occupied == count->GetSInt();
            return result;
        }

        bool SameRegistry(const Registry& first, const Registry& second)
        {
            if (!first.consistent || !second.consistent || first.manager.get() != second.manager.get() ||
                first.objects.size() != second.objects.size()) {
                return false;
            }
            for (std::size_t i = 0; i < first.objects.size(); ++i) {
                if (first.objects[i].get() != second.objects[i].get() ||
                    first.menus[i].registryIndex != second.menus[i].registryIndex ||
                    first.menus[i].name != second.menus[i].name) {
                    return false;
                }
            }
            return true;
        }

        void ReadPages(Scan& scan, Menu& menu, const ObjPtr& object)
        {
            const auto* property = object->GetProperty("Pages");
            if (!property) {
                throw std::runtime_error("Pages property unavailable");
            }
            auto pages = GetArray(property);
            if (!pages) {
                // A menu can have no named pages and use only the default page.
                if (property->IsArray() || property->IsNoneArray()) {
                    return;
                }
                throw std::runtime_error("Pages property is not an array");
            }
            if (pages->size() >= maxPages || scan.totalPages + pages->size() > maxTotalPages) {
                throw std::runtime_error("MCM page count exceeds capture limit");
            }
            for (RE::BSScript::Array::size_type i = 0; i < pages->size(); ++i) {
                auto name = Text(&(*pages)[i]);
                if (IsPlaceholderPage(name)) {
                    continue;
                }
                scan.textBytes += name.size();
                if (scan.textBytes > maxReportText) {
                    throw std::runtime_error("MCM page text exceeds capture limit");
                }
                menu.pages.push_back(Page{ .index = static_cast<int>(i), .name = std::move(name) });
                ++scan.totalPages;
            }
        }

        // Read the SkyUI page buffers only after the Papyrus stack returned.
        void ReadPage(Scan& scan, Page& page, const ObjPtr& object)
        {
            const auto* pageNumber = object->GetVariable("_currentPageNum");
            if (!pageNumber || !pageNumber->IsInt() || pageNumber->GetSInt() != page.index + 1 ||
                Text(object->GetVariable("_currentPage")) != page.name) {
                throw std::runtime_error("Callback did not leave the requested page selected");
            }
            auto flags = Buffer(object, "_optionFlagsBuf");
            auto labels = Buffer(object, "_textBuf");
            auto numbers = Buffer(object, "_numValueBuf");
            auto states = Buffer(object, "_stateOptionMap");
            if (!flags || !labels || !numbers || flags->empty() || flags->size() > maxSlots ||
                labels->size() != flags->size() || numbers->size() != flags->size() ||
                (states && states->size() != flags->size())) {
                throw std::runtime_error("SkyUI option buffers unavailable or mismatched");
            }
            bool invalidKey = false;
            for (RE::BSScript::Array::size_type i = 0; i < flags->size(); ++i) {
                const auto& flag = (*flags)[i];
                if (!flag.IsInt()) {
                    throw std::runtime_error("Invalid option type buffer");
                }
                auto packed = flag.GetUInt();
                if (!IsKeyMap(packed)) {
                    continue;
                }
                if (scan.totalOptions >= maxOptions) {
                    throw std::runtime_error("MCM option count exceeds capture limit");
                }
                Option option;
                option.index = static_cast<int>(i);
                option.flags = OptionFlags(packed);
                option.label = Text(&(*labels)[i]);
                if (states) {
                    auto state = Text(&(*states)[i]);
                    if (!state.empty()) {
                        option.state = std::move(state);
                    }
                }
                scan.textBytes += option.label.size() + (option.state ? option.state->size() : 0);
                if (scan.textBytes > maxReportText) {
                    throw std::runtime_error("MCM option text exceeds capture limit");
                }
                const auto& numeric = (*numbers)[i];
                if (numeric.IsFloat()) {
                    option.key = KeyCode(numeric.GetFloat());
                }
                invalidKey |= !option.key.has_value();
                page.options.push_back(std::move(option));
                ++scan.totalOptions;
            }
            page.status = invalidKey ? "error" : "complete";
            if (invalidKey) {
                page.detail = "Keymap numeric value is not a representable integer";
            }
        }

        void WriteReport(const Scan& scan, const std::optional<std::string>& error)
        {
            const auto path = directory / "mcm-runtime.json";
            const auto temporary = directory / "mcm-runtime.json.tmp";
            std::ofstream output(temporary, std::ios::binary | std::ios::trunc);
            output.exceptions(std::ios::badbit | std::ios::failbit);
            WriteJson(output, scan.request, !error, error, scan.registry.menus);
            output.close();
            std::filesystem::rename(temporary, path);
        }

        void Finish(std::optional<std::string> error)
        {
            auto scan = std::move(active);
            if (!scan) {
                return;
            }
            scan->signal->stopped.store(true);
            try {
                WriteReport(*scan, error);
                SKSE::log::info("MCM capture finished: {} menus, {} options, {}",
                    scan->registry.menus.size(), scan->totalOptions,
                    error ? *error : "complete");
            } catch (const std::exception& failure) {
                SKSE::log::error("MCM capture report: {}", failure.what());
            }
        }

        void Abort(std::string error, bool timedOut = false)
        {
            auto& scan = *active;
            if (timedOut || (scan.phase != Phase::readiness && scan.completed && !scan.completed->load())) {
                unsafeAfterAbort = true;
            }
            for (std::size_t i = scan.menuIndex; i < scan.registry.menus.size(); ++i) {
                auto& menu = scan.registry.menus[i];
                if (menu.status == "error") {
                    continue;
                }
                if (i == scan.menuIndex && scan.phase != Phase::readiness) {
                    menu.status = timedOut ? "timeout" : "partial";
                    menu.detail = error;
                    if (scan.pageIndex < menu.pages.size() &&
                        menu.pages[scan.pageIndex].status == "skipped") {
                        auto& page = menu.pages[scan.pageIndex];
                        page.status = timedOut ? "timeout" : "error";
                        page.detail = error;
                    }
                } else {
                    menu.status = "skipped";
                    menu.detail = error;
                }
            }
            Finish(std::move(error));
        }

        bool JournalOpen()
        {
            auto* ui = RE::UI::GetSingleton();
            return !ui || ui->IsMenuOpen("Journal Menu");
        }

        void Dispatch(Scan& scan, Phase phase, const char* method, RE::BSScript::IFunctionArguments* args)
        {
            scan.phase = phase;
            scan.deadline = Clock::now() + callTimeout;
            scan.completed = std::make_shared<std::atomic_bool>(false);
            auto* vm = RE::BSScript::Internal::VirtualMachine::GetSingleton();
            RE::BSTSmartPointer<RE::BSScript::IStackCallbackFunctor> callback(
                new Completion(scan.completed));
            if (!vm || !vm->DispatchMethodCall(scan.registry.objects[scan.menuIndex], method, args, callback)) {
                throw std::runtime_error(std::string("Papyrus dispatch rejected: ") + method);
            }
        }

        void NextMenu(Scan& scan)
        {
            while (scan.menuIndex < scan.registry.menus.size() &&
                   scan.registry.menus[scan.menuIndex].status == "error") {
                ++scan.menuIndex;
            }
            if (scan.menuIndex == scan.registry.menus.size()) {
                // Registration may change while callbacks run. Preserve the
                // captured snapshot but do not claim complete in that case.
                try {
                    auto latest = ReadRegistry();
                    if (!SameRegistry(scan.registry, latest)) {
                        for (std::size_t i = 0; i < latest.menus.size(); ++i) {
                            auto& current = latest.menus[i];
                            const auto existed = std::ranges::any_of(scan.registry.menus, [&](const Menu& menu) {
                                return menu.registryIndex == current.registryIndex;
                            });
                            if (!existed && scan.registry.menus.size() < maxMenus) {
                                current.detail = "Registry changed after capture started";
                                const auto bytes = current.name.size() + current.script.size() +
                                    (current.plugin ? current.plugin->size() : 0);
                                if (scan.textBytes + bytes <= maxReportText) {
                                    scan.textBytes += bytes;
                                    scan.registry.menus.push_back(std::move(current));
                                }
                            }
                        }
                        Finish("MCM registry changed during capture");
                        return;
                    }
                } catch (const std::exception& error) {
                    Finish(std::string("Could not verify final registry: ") + error.what());
                    return;
                }
                const bool complete = std::ranges::all_of(scan.registry.menus, [](const Menu& menu) {
                    return menu.status == "complete";
                });
                Finish(complete ? std::nullopt :
                    std::optional<std::string>("One or more registered menus could not be fully captured"));
                return;
            }
            scan.pageIndex = 0;
            if (scan.totalPages >= maxTotalPages) {
                throw std::runtime_error("MCM page count exceeds capture limit");
            }
            scan.registry.menus[scan.menuIndex].pages.push_back(Page{ .index = -1 });
            ++scan.totalPages;
            Dispatch(scan, Phase::open, "OpenConfig", RE::MakeFunctionArguments());
        }

        void NextPage(Scan& scan)
        {
            auto& menu = scan.registry.menus[scan.menuIndex];
            ++scan.pageIndex;
            if (scan.pageIndex >= menu.pages.size()) {
                Dispatch(scan, Phase::close, "CloseConfig", RE::MakeFunctionArguments());
                return;
            }
            auto& page = menu.pages[scan.pageIndex];
            Dispatch(scan, Phase::page, "SetPage",
                     RE::MakeFunctionArguments(RE::BSFixedString(page.name), std::int32_t(page.index)));
        }

        void Tick()
        {
            if (!active) {
                return;
            }
            auto& scan = *active;
            const auto now = Clock::now();
            if (now - scan.started >= overallTimeout) {
                Abort("Overall MCM capture time limit reached", true);
                return;
            }
            if (JournalOpen()) {
                if (scan.phase != Phase::readiness) {
                    Abort("Journal opened during capture; stopped further dispatch");
                    return;
                }
                if (now - scan.started >= readinessTimeout) {
                    Abort("Journal was open during readiness");
                }
                return;
            }

            auto* ui = RE::UI::GetSingleton();
            if (ui && (ui->GameIsPaused() || ui->IsMenuOpen("Loading Menu"))) {
                if (scan.phase != Phase::readiness) {
                    Abort("Game paused during capture; stopped further dispatch");
                } else if (now - scan.started >= readinessTimeout) {
                    Abort("Game paused during readiness");
                }
                return;
            }

            if (scan.phase == Phase::readiness) {
                if (now < scan.nextProbe) {
                    return;
                }
                scan.nextProbe = now + 2s;
                try {
                    auto latest = ReadRegistry();
                    const bool stable = scan.registryReady && SameRegistry(scan.registry, latest);
                    scan.registry = std::move(latest);
                    scan.registryReady = true;
                    if (!stable) {
                        scan.stableSince = now;
                    }
                    if (stable && now - scan.stableSince >= quietPeriod && !scan.registry.menus.empty()) {
                        SKSE::log::info("MCM capture discovered {} registered menus", scan.registry.menus.size());
                        scan.textBytes = scan.registry.textBytes;
                        NextMenu(scan);
                        return;
                    }
                    scan.readinessDetail = !scan.registry.consistent ? "MCM registration count does not match occupied slots" :
                        scan.registry.menus.empty() ? "No registered MCM menus observed" : "MCM registration did not settle";
                } catch (const std::exception& error) {
                    if (scan.phase != Phase::readiness) {
                        throw;
                    }
                    scan.registryReady = false;
                    scan.readinessDetail = error.what();
                }
                if (now - scan.started >= readinessTimeout) {
                    Abort(scan.readinessDetail);
                }
                return;
            }

            if (!scan.completed->load()) {
                if (now >= scan.deadline) {
                    // The old stack may still execute. Never dispatch another
                    // method, including CloseConfig, into a timed-out capture.
                    Abort("Papyrus callback timed out; stopped further dispatch", true);
                }
                return;
            }
            auto& menu = scan.registry.menus[scan.menuIndex];
            auto& object = scan.registry.objects[scan.menuIndex];
            if (scan.phase == Phase::close) {
                const bool complete = !menu.detail && std::ranges::all_of(menu.pages, [](const Page& page) {
                    return page.status == "complete";
                });
                menu.status = complete ? "complete" : "partial";
                ++scan.menuIndex;
                NextMenu(scan);
                return;
            }
            if (scan.phase == Phase::open) {
                try {
                    ReadPages(scan, menu, object);
                } catch (const std::exception& error) {
                    menu.detail = error.what();
                }
            }
            auto& page = menu.pages[scan.pageIndex];
            try {
                ReadPage(scan, page, object);
            } catch (const std::exception& error) {
                page.status = "error";
                page.detail = error.what();
            }
            NextPage(scan);
        }

        void Start(Request request)
        {
            if (!SKSE::GetTaskInterface()) {
                throw std::runtime_error("SKSE task interface unavailable");
            }
            std::filesystem::remove(directory / "mcm-runtime.json");
            active = std::make_unique<Scan>(std::move(request));
            auto signal = active->signal;
            // Only one queued tick per capture. The main thread performs every
            // VM read, dispatch and report write. A previous signal cannot
            // resume a new capture even if its queued task runs after loading.
            std::thread([signal] {
                while (!signal->stopped.load()) {
                    if (!signal->queued.exchange(true)) {
                        SKSE::GetTaskInterface()->AddTask([signal] {
                            if (active && active->signal == signal && !signal->stopped.load()) {
                                try {
                                    Tick();
                                } catch (const std::exception& error) {
                                    Abort(error.what());
                                }
                            }
                            signal->queued.store(false);
                        });
                    }
                    std::this_thread::sleep_for(100ms);
                }
            }).detach();
        }

        std::optional<Request> ReadRequest()
        {
            const auto path = directory / "mcm-request.txt";
            if (!std::filesystem::is_regular_file(path) || std::filesystem::file_size(path) > 1024) {
                return std::nullopt;
            }
            std::ifstream input(path);
            return ParseRequest(input);
        }

        bool Matches(const Request& request, SKSE::MessagingInterface::Message* message)
        {
            if (!message->data || message->dataLen > 1024) {
                return false;
            }
            std::string save(static_cast<const char*>(message->data), message->dataLen);
            if (const auto nul = save.find('\0'); nul != save.npos) {
                save.resize(nul);
            }
            return request.save == save || request.save == std::filesystem::path(save).stem().string();
        }
    }

    void OnMessage(SKSE::MessagingInterface::Message* message)
    {
        try {
            switch (message->type) {
            case SKSE::MessagingInterface::kPreLoadGame:
                if (active) {
                    Abort("New save load interrupted MCM capture");
                }
                pending.reset();
                if (auto request = ReadRequest(); request && Matches(*request, message)) {
                    pending = std::move(request);
                }
                break;
            case SKSE::MessagingInterface::kPostLoadGame:
                if (auto request = std::exchange(pending, std::nullopt); request && message->data &&
                    !unsafeAfterAbort && consumedRequests.size() < 1024 && !consumedRequests.contains(request->id)) {
                    consumedRequests.insert(request->id);
                    Start(std::move(*request));
                }
                break;
            case SKSE::MessagingInterface::kNewGame:
                pending.reset();
                if (active) {
                    Abort("New game interrupted MCM capture");
                }
                break;
            default:
                break;
            }
        } catch (const std::exception& error) {
            SKSE::log::error("MCM capture: {}", error.what());
            if (active) {
                Abort(error.what());
            }
        }
    }
}
