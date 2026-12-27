#include "passive_capture.h"
#include "passive_protocol.h"

#include <RE/Skyrim.h>
#include <Windows.h>

#include <array>
#include <filesystem>
#include <fstream>
#include <memory>
#include <random>
#include <sstream>
#include <stdexcept>

namespace PassiveCapture
{
    namespace {
        const std::filesystem::path directory = "Data/SKSE/Plugins/KeybindDiscovery";
        std::unique_ptr<Lifecycle> lifecycle;
        std::mutex publicationMutex;
        std::mutex readBoundaryMutex;
        std::string skseVersion;
        bool compatible = false;

        // SKSE 2.0.20 Hooks_SaveLoad.cpp:120-125 sends NewGame only AFTER
        // NewGame_Internal. Until main-thread confinement of that game
        // operation is independently verified, its notification and our own
        // boundary guard cannot rule out an off-thread VM reset during reads.
        constexpr bool newGameThreadConfinementVerified = false;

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

        Capability SnapshotRecipients(Session& active)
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

        Capability SnapshotControls(Session& active)
        {
            const auto* map = RE::ControlMap::GetSingleton();
            if (!map) {
                return {"control_map_raw", "unavailable", "ControlMap singleton missing"};
            }
            // This CommonLib build includes AE and VR. The SE 1.5.97
            // layout has 17 context pointers and three documented device
            // arrays (SKSE 2.0.20 GameInput.h InputManager). AE
            // adds a marketplace context; later fields shift. Read only
            // the common prefix and report SE raw context/device indices.
            constexpr std::uint32_t seContextCount = 17;
            constexpr std::uint32_t seDeviceCount = 3;
            static_assert(RE::UserEvents::INPUT_CONTEXT_ID::kTotal >= seContextCount);
            bool partial = false;
            for (std::uint32_t context = 0; context < seContextCount; ++context) {
                const auto* data = map->controlMap[context];
                if (!data) continue;
                for (std::uint32_t device = 0; device < seDeviceCount; ++device) {
                    const auto& entries = data->deviceMappings[device];
                    if (entries.size() > maxEvents || entries.size() > entries.capacity() ||
                        (entries.size() && !entries.data())) {
                        partial = true;
                        continue;
                    }
                    for (std::uint32_t i = 0; i < entries.size(); ++i) {
                        if (active.Events().size() >= maxEvents) {
                            partial = true;
                            break;
                        }
                        const auto& entry = entries[i];
                        auto name = CopyText(entry.eventID.c_str());
                        if (!name) {
                            partial = true;
                            continue;
                        }
                        Event row{Kind::control_map, Operation::mapping};
                        row.control = std::move(name);
                        row.context = context;
                        row.device = device;
                        row.rawKey = entry.inputKey;
                        row.rawModifier = entry.modifier;
                        row.indexInContext = entry.indexInContext;
                        row.remappable = entry.remappable;
                        row.linked = entry.linked;
                        row.groupFlags = entry.userEventGroupFlag.underlying();
                        if (!active.Publish(active.Generation(), row)) partial = true;
                    }
                }
            }
            // Even complete enumeration is provisional until compared
            // against the same runtime's actual controls. Gamepad mapping
            // and enabled/context-stack fields require separate layout proof.
            return {"control_map_raw", "partial", partial ?
                "Bounded raw snapshot; some entries unavailable; live normalization and layout comparison pending" :
                "Raw mappings captured; linked targets, enabled flags, context stack and gamepad type unverified"};
        }

        Capability SnapshotDescriptors(Session& active)
        {
            auto* vm = RE::BSScript::Internal::VirtualMachine::GetSingleton();
            if (!vm) {
                return {"registration_descriptors", "unavailable", "Papyrus VM missing"};
            }
            constexpr std::array classes{"Form", "Alias", "ActiveMagicEffect"};
            constexpr std::array names{"RegisterForKey", "UnregisterForKey", "UnregisterForAllKeys",
                "RegisterForControl", "UnregisterForControl", "UnregisterForAllControls"};
            bool allMatched = true;
            for (const auto* className : classes) {
                RE::BSTSmartPointer<RE::BSScript::ObjectTypeInfo> type;
                const bool linked = vm->GetScriptObjectTypeNoLoad(RE::BSFixedString(className), type) && type &&
                    type->linkedValid == RE::BSScript::ObjectTypeInfo::LinkValidState::kLinkedValid;
                for (std::size_t i = 0; i < names.size(); ++i) {
                    Event row{Kind::native_descriptor, Operation::descriptor};
                    row.declaringScript = className;
                    row.function = names[i];
                    const RE::BSScript::IFunction* descriptor = nullptr;
                    bool ambiguous = false;
                    if (linked) {
                        const auto* members = type->data ? type->GetMemberFuncIter() : nullptr;
                        const auto count = type->GetNumMemberFuncs();
                        if (members && count <= 2048) {
                            for (std::uint32_t n = 0; n < count; ++n) {
                                const auto& function = members[n].func;
                                if (function && function->GetName() == RE::BSFixedString(names[i])) {
                                    if (descriptor) ambiguous = true;
                                    descriptor = function.get();
                                }
                            }
                        }
                    }
                    bool matched = false;
                    if (descriptor && !ambiguous) {
                        row.native = descriptor->GetIsNative();
                        row.isStatic = descriptor->GetIsStatic();
                        row.parameterCount = descriptor->GetParamCount();
                        row.returnType = static_cast<std::uint32_t>(descriptor->GetReturnType().GetUnmangledRawType());
                        const bool all = i == 2 || i == 5;
                        const auto expectedType = i < 3 ? RE::BSScript::TypeInfo::RawType::kInt :
                            RE::BSScript::TypeInfo::RawType::kString;
                        if (row.parameterCount == 1) {
                            RE::BSFixedString parameterName;
                            RE::BSScript::TypeInfo typeInfo;
                            descriptor->GetParam(0, parameterName, typeInfo);
                            row.parameterType = static_cast<std::uint32_t>(typeInfo.GetUnmangledRawType());
                        }
                        matched = descriptor->GetObjectTypeName() == RE::BSFixedString(className) &&
                            row.native == true && row.isStatic == false && row.parameterCount == (all ? 0u : 1u) &&
                            row.returnType == 0 && (all || row.parameterType == static_cast<std::uint32_t>(expectedType));
                    }
                    row.detail = matched ? "metadata_matches_expected; ABI not proven" :
                        ambiguous ? "ambiguous_descriptor" : !descriptor ? "descriptor_unavailable" : "metadata_mismatch";
                    if (!active.Publish(active.Generation(), row) || !matched) allMatched = false;
                }
            }
            return {"registration_descriptors", allMatched ? "observed" : "partial",
                "Read-only metadata for 18 allowlisted natives; no callback address or dispatch ABI validated"};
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
            std::lock_guard publication(publicationMutex);
            if (!lifecycle->IsCurrent(active.Generation())) {
                std::filesystem::remove(temporary);
                return;
            }
            if (!MoveFileExW(temporary.c_str(), path.c_str(), MOVEFILE_REPLACE_EXISTING | MOVEFILE_WRITE_THROUGH)) {
                throw std::runtime_error("could not atomically replace passive report");
            }
        }

        void Collect(std::uint64_t generation)
        {
            auto session = lifecycle->Snapshot(generation);
            if (!session) return;
            std::vector<Capability> caps{
                {"registration_hook", "unavailable", "Exact SKSE 2.0.20 hook ABI and forwarding fixture not validated"},
                {"passive_mcm", "unavailable", "Natural page-buffer observation pending hook validation"},
            };
            // Acquire the load/read boundary before checking the generation
            // and successful-load thread. Pre-load invalidation acquires the
            // same guard before the actual SKSE LoadGame target begins. The
            // guard is released before report serialization and publication.
            std::string unavailableReason;
            if (!session->Loaded()) unavailableReason = "Save load failed";
            else if (!compatible) unavailableReason = "Unvalidated SKSE version";
            else {
                std::lock_guard readBoundary(readBoundaryMutex);
                if (!lifecycle->CanRead(generation, GetCurrentThreadId())) {
                    unavailableReason = "Load generation or successful-load thread does not match task";
                } else if (!newGameThreadConfinementVerified) {
                    unavailableReason = "NewGame notification follows engine reset; main-thread confinement unverified";
                } else {
                    // Game task affinity must also agree with the documented
                    // engine main-thread ID before touching VM or ControlMap.
                    const auto* main = RE::Main::GetSingleton();
                    if (!main || main->threadID != GetCurrentThreadId()) {
                        unavailableReason = "Task is not on the verified engine main thread";
                    }
                }
                if (unavailableReason.empty()) {
                    const auto snapshot = [&](const char* name, Capability (*read)(Session&)) {
                        try {
                            if (lifecycle->IsCurrent(generation)) {
                                caps.push_back(read(*session));
                            } else {
                                caps.push_back({name, "unavailable", "Load generation superseded"});
                            }
                        } catch (const std::exception&) {
                            caps.push_back({name, "partial", "Read-only snapshot failed"});
                        }
                    };
                    snapshot("registration_descriptors", SnapshotDescriptors);
                    snapshot("recipient_snapshot", SnapshotRecipients);
                    snapshot("control_map_raw", SnapshotControls);
                }
            }
            if (!unavailableReason.empty()) {
                for (const auto* name : {"registration_descriptors", "recipient_snapshot", "control_map_raw"}) {
                    caps.push_back({name, "unavailable", unavailableReason});
                }
            }
            // This is a single bounded report from an explicit post-load
            // task, never I/O from a native hook or Papyrus callback.
            if (!lifecycle->IsCurrent(generation)) return;
            WriteReport(*session, caps);
            SKSE::log::info("Passive keybind snapshot: {} observations, {} dropped", session->Events().size(), session->Dropped());
        }
    }

    void Initialize(std::uint32_t version) noexcept
    {
        try {
            skseVersion = std::to_string((version >> 24) & 0xFF) + '.' +
                std::to_string((version >> 16) & 0xFF) + '.' + std::to_string((version >> 4) & 0xFFF);
            compatible = version == 0x02000140; // SKSE packed version 2.0.20.0
            std::random_device random;
            std::ostringstream id;
            for (int i = 0; i < 4; ++i) id << std::hex << std::setw(8) << std::setfill('0') << random();
            lifecycle = std::make_unique<Lifecycle>(id.str());
        } catch (const std::exception& error) {
            SKSE::log::error("Passive keybind discovery unavailable: {}", error.what());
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
                    std::lock_guard readBoundary(readBoundaryMutex);
                    return lifecycle->BeginLoad();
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
                std::lock_guard readBoundary(readBoundaryMutex);
                lifecycle->BeginLoad();
                return true;
            }
            case SKSE::MessagingInterface::kPostLoadGame: {
                const auto load = lifecycle->FinishLoad(message->data != nullptr, GetCurrentThreadId());
                if (load.generation) {
                    const auto generation = *load.generation;
                    if (auto* tasks = SKSE::GetTaskInterface()) {
                        tasks->AddTask([generation] {
                            try {
                                Collect(generation);
                            } catch (const std::exception& error) {
                                SKSE::log::error("Passive keybind snapshot: {}", error.what());
                            }
                        });
                    } else {
                        SKSE::log::error("Passive keybind snapshot unavailable: SKSE task interface missing");
                    }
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
