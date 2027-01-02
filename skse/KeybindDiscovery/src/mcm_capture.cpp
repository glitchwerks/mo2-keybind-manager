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
#include <tuple>

namespace McmCapture
{
    namespace
    {
        using Object = RE::BSScript::Object;
        using ObjPtr = RE::BSTSmartPointer<Object>;
        using ArrayPtr = RE::BSTSmartPointer<RE::BSScript::Array>;
        using Value = RE::BSScript::Variable;
        using MaybeValue = std::optional<Value>;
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
            std::string source = "unknown";
            std::optional<std::string> detail;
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

        std::string Text(const MaybeValue& value)
        {
            return Text(value ? &*value : nullptr);
        }

        ArrayPtr GetArray(const MaybeValue& value)
        {
            return GetArray(value ? &*value : nullptr);
        }

        // CommonLib's direct lookup compares interned string pointers. PEX
        // symbol spelling can differ in case, so compare the VM metadata using
        // BSFixedString's case-insensitive string-view equality instead.
        MaybeValue ReadAt(const ObjPtr& object, const RE::BSScript::ObjectTypeInfo* declaring,
                          std::uint32_t local, std::uint32_t flattened, std::string* method = nullptr)
        {
            auto* vm = RE::BSScript::Internal::VirtualMachine::GetSingleton();
            Value value;
            if (vm && vm->GetVariableValue(object, flattened, value)) {
                if (method) {
                    *method = "VM flattened index=" + std::to_string(flattened);
                }
                return value;
            }
            if (vm && declaring &&
                vm->GetVariableValue(object->GetHandle(), declaring->GetName(), static_cast<std::int32_t>(local), value)) {
                if (method) {
                    *method = "VM class-local index=" + std::to_string(local);
                }
                return value;
            }
            if (method) {
                *method = "direct flattened index=" + std::to_string(flattened);
            }
            return object->variables[flattened];
        }

        MaybeValue FindVariable(const ObjPtr& object, std::string_view name, std::string* method = nullptr)
        {
            for (auto* type = object->GetTypeInfo(); type; type = type->GetParent()) {
                const auto* vars = type->GetVariableIter();
                if (!vars) {
                    continue;
                }
                for (std::uint32_t i = 0; i < type->GetNumVariables(); ++i) {
                    if (vars[i].name == name) {
                        const auto* parent = type->GetParent();
                        const auto offset = parent ? parent->GetTotalNumVariables() : 0;
                        return ReadAt(object, type, i, offset + i, method);
                    }
                }
            }
            if (method) {
                *method = "symbol missing from metadata";
            }
            return std::nullopt;
        }

        MaybeValue FindProperty(const ObjPtr& object, std::string_view name)
        {
            // The SkyUI fields we inspect are auto properties.
            const auto backing = "::" + std::string(name) + "_var";
            if (auto value = FindVariable(object, backing)) {
                return value;
            }
            for (auto* type = object->GetTypeInfo(); type; type = type->GetParent()) {
                const auto* props = type->GetPropertyIter();
                if (!props) {
                    continue;
                }
                for (std::uint32_t i = 0; i < type->GetNumProperties(); ++i) {
                    const auto& prop = props[i];
                    if (prop.name == name &&
                        prop.info.autoVarIndex < object->GetTypeInfo()->GetTotalNumVariables()) {
                        return ReadAt(object, nullptr, 0, prop.info.autoVarIndex);
                    }
                }
            }
            return std::nullopt;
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

        std::string Describe(const MaybeValue& value)
        {
            if (!value) {
                return "missing";
            }
            std::string result = "type=" + std::to_string(
                static_cast<unsigned>(value->GetType().GetUnmangledRawType()));
            if (auto array = GetArray(value)) {
                result += ", size=" + std::to_string(array->size()) + ", element_type=" +
                    std::to_string(static_cast<unsigned>(array->type_info().GetUnmangledRawType()));
            } else if (value->IsArray()) {
                result += ", null array";
            } else if (value->IsInt()) {
                result += ", value=" + std::to_string(value->GetSInt());
            }
            return result;
        }

        Menu DescribeMenu(const ObjPtr& object, int index, std::string name)
        {
            Menu menu;
            menu.registryIndex = index;
            menu.name = std::move(name);
            if (!object || !object->IsValid() || !IsScript(*object, "SKI_ConfigBase")) {
                menu.status = "error";
                menu.detail = "Registered slot has no valid SKI_ConfigBase object";
                return menu;
            }
            menu.script = CheckedText(object->GetTypeInfo()->GetName());
            if (const auto id = FindVariable(object, "_configID"); id && id->IsInt()) {
                menu.registrationId = id->GetSInt();
            }
            if (menu.name.empty()) {
                const auto property = FindProperty(object, "ModName");
                if (property && property->IsString()) {
                    menu.name = Text(property);
                }
            }
            auto* form = static_cast<RE::TESQuest*>(
                object->Resolve(static_cast<RE::VMTypeID>(RE::FormType::Quest)));
            if (form) {
                menu.form = form->GetFormID();
                if (const auto* file = form->GetFile(0)) {
                    menu.plugin = CheckedText(file->GetFilename());
                }
            }
            return menu;
        }

        void AddMenu(Registry& registry, ObjPtr object, Menu menu)
        {
            if (registry.menus.size() >= maxMenus) {
                throw std::runtime_error("MCM registration count exceeds capture limit");
            }
            registry.textBytes += menu.name.size() + menu.script.size() +
                (menu.plugin ? menu.plugin->size() : 0);
            if (registry.textBytes > maxReportText) {
                throw std::runtime_error("MCM registry text exceeds capture limit");
            }
            registry.objects.push_back(std::move(object));
            registry.menus.push_back(std::move(menu));
        }

        // Base scripts set the manager and nonnegative registration id only
        // after RegisterMod succeeds. This is generic registration evidence,
        // even where a replacement manager stores the complete roster natively.
        bool RegisteredInstance(const ObjPtr& candidate, const ObjPtr& manager)
        {
            const auto owner = FindVariable(candidate, "_configManager");
            const auto id = FindVariable(candidate, "_configID");
            const auto initialized = FindVariable(candidate, "_initialized");
            return candidate->IsInitialized() && owner && owner->IsObject() &&
                owner->GetObject().get() == manager.get() && id && id->IsInt() &&
                id->GetSInt() >= 0 && initialized && initialized->IsBool() &&
                initialized->GetBool();
        }

        Registry ReadRegistry()
        {
            auto* vm = RE::BSScript::Internal::VirtualMachine::GetSingleton();
            if (!vm) {
                throw std::runtime_error("Papyrus VM unavailable");
            }
            Registry result;
            std::vector<ObjPtr> candidates;
            {
                RE::BSSpinLockGuard lock(vm->attachedScriptsLock);
                for (const auto& entry : vm->attachedScripts) {
                    for (const auto& attached : entry.second) {
                        if (!attached || !attached->IsValid()) {
                            continue;
                        }
                        if (IsScript(*attached, "SKI_ConfigManager")) {
                            if (result.manager && result.manager.get() != attached.get()) {
                                throw std::runtime_error("Multiple attached MCM config managers");
                            }
                            result.manager = ObjPtr(attached.get());
                        } else if (IsScript(*attached, "SKI_ConfigBase")) {
                            if (candidates.size() >= maxMenus) {
                                throw std::runtime_error("Attached MCM candidate count exceeds capture limit");
                            }
                            candidates.emplace_back(attached.get());
                        }
                    }
                }
            }
            if (!result.manager) {
                throw std::runtime_error("No attached MCM config manager");
            }
            // Replacement managers can retain BUSY while the Journal is closed.
            // Do not mutate that state. A repeated, stable sample is useful as
            // registration evidence but never proves the authoritative roster.
            const auto managerState = CheckedText(result.manager->currentState);
            const bool managerBusy = RE::BSFixedString(managerState) == "BUSY";
            std::string configLookup, nameLookup, countLookup;
            const auto configValue = FindVariable(result.manager, "_modConfigs", &configLookup);
            const auto nameValue = FindVariable(result.manager, "_modNames", &nameLookup);
            const auto count = FindVariable(result.manager, "_configCount", &countLookup);
            auto configs = GetArray(configValue);
            auto names = GetArray(nameValue);
            const auto layout = "manager state=" + (managerState.empty() ? std::string("<default>") : managerState) +
                "; _modConfigs (" + configLookup + ", " + Describe(configValue) +
                "), _modNames (" + nameLookup + ", " + Describe(nameValue) +
                "), _configCount (" + countLookup + ", " + Describe(count) + ")";
            bool replacementRoster = false;
            for (auto* type = result.manager->GetTypeInfo(); type; type = type->GetParent()) {
                const auto* members = type->GetMemberFuncIter();
                if (!members) {
                    continue;
                }
                for (std::uint32_t i = 0; i < type->GetNumMemberFuncs(); ++i) {
                    if (members[i].func && members[i].func->GetName() == "SyncConfigs") {
                        replacementRoster = true;
                    }
                }
            }
            const bool stockReadable = configs && names && configs->size() == names->size() &&
                BoundedArrayLength(configs->size(), maxMenus);
            int occupied = 0;
            std::set<Object*> seen;
            if (stockReadable) {
                for (RE::BSScript::Array::size_type index = 0; index < configs->size(); ++index) {
                    const auto& entry = (*configs)[index];
                    const auto& label = (*names)[index];
                    ObjPtr object = entry.IsObject() ? entry.GetObject() : ObjPtr{};
                    auto name = label.IsString() ? Text(&label) : std::string{};
                    if (!object && name.empty()) {
                        continue;
                    }
                    if (object) {
                        ++occupied;
                    }
                    auto menu = DescribeMenu(object, static_cast<int>(index), std::move(name));
                    if (object && !seen.insert(object.get()).second) {
                        menu.status = "error";
                        menu.detail = "Duplicate registered MCM object";
                    }
                    AddMenu(result, std::move(object), std::move(menu));
                }
            }
            const bool stockConsistent = stockReadable && count && count->IsInt() &&
                occupied == count->GetSInt();

            std::size_t validated = 0;
            std::size_t extras = 0;
            for (const auto& candidate : candidates) {
                if (!RegisteredInstance(candidate, result.manager)) {
                    continue;
                }
                ++validated;
                if (seen.insert(candidate.get()).second) {
                    ++extras;
                    AddMenu(result, candidate, DescribeMenu(candidate, 0, {}));
                }
            }
            if (managerState != CheckedText(result.manager->currentState)) {
                throw std::runtime_error("MCM manager state changed during registry sample");
            }
            if (IsAuthoritativeRoster(stockConsistent, extras, replacementRoster, managerBusy)) {
                result.source = "manager_arrays";
                result.consistent = true;
                result.detail = layout;
                return result;
            }

            result.source = "registered_instances";
            result.detail = layout + "; attached SKI_ConfigBase candidates=" +
                std::to_string(candidates.size()) + ", validated registrations=" +
                std::to_string(validated) + ", beyond usable arrays=" + std::to_string(extras) +
                "; " + (replacementRoster ? std::string("manager exposes SyncConfigs; ") : std::string{}) +
                (managerBusy ? std::string("manager remains BUSY; ") : std::string{}) +
                "native or replacement manager roster is unverified";
            result.consistent = !result.menus.empty();

            // IDs from replacement managers can duplicate or be native counts,
            // so use a deterministic report ordinal and keep the actual id.
            std::vector<std::size_t> order;
            order.reserve(result.menus.size());
            for (std::size_t i = 0; i < result.menus.size(); ++i) {
                order.push_back(i);
            }
            auto key = [&](std::size_t i) {
                const auto& row = result.menus[i];
                return std::tie(row.form, row.script, row.name, row.registrationId);
            };
            std::stable_sort(order.begin(), order.end(), [&](auto a, auto b) { return key(a) < key(b); });
            std::vector<ObjPtr> sortedObjects;
            std::vector<Menu> sortedMenus;
            for (auto i : order) {
                result.menus[i].registryIndex = static_cast<int>(sortedMenus.size());
                sortedObjects.push_back(std::move(result.objects[i]));
                sortedMenus.push_back(std::move(result.menus[i]));
            }
            result.objects = std::move(sortedObjects);
            result.menus = std::move(sortedMenus);
            return result;
        }
        bool SameRegistry(const Registry& first, const Registry& second)
        {
            if (!first.consistent || !second.consistent || first.source != second.source || first.manager.get() != second.manager.get() ||
                first.objects.size() != second.objects.size() || first.detail != second.detail) {
                return false;
            }
            for (std::size_t i = 0; i < first.objects.size(); ++i) {
                if (first.objects[i].get() != second.objects[i].get() ||
                    first.menus[i].registryIndex != second.menus[i].registryIndex ||
                    first.menus[i].registrationId != second.menus[i].registrationId ||
                    first.menus[i].name != second.menus[i].name) {
                    return false;
                }
            }
            return true;
        }

        void ReadPages(Scan& scan, Menu& menu, const ObjPtr& object)
        {
            const auto property = FindProperty(object, "Pages");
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

        // Record the retrieved VM variable alongside its array and lookup
        // method. Do not accept a value merely because its array is allocated.
        struct OptionBuffer
        {
            MaybeValue value;
            ArrayPtr array;
            std::string lookup;
        };

        OptionBuffer ObserveBuffer(const ObjPtr& object, const char* name)
        {
            OptionBuffer result;
            result.value = FindVariable(object, name, &result.lookup);
            result.array = GetArray(result.value);
            return result;
        }

        bool IsArrayOf(const OptionBuffer& buffer, RE::BSScript::TypeInfo::RawType arrayType,
                       RE::BSScript::TypeInfo::RawType elementType)
        {
            return buffer.value && buffer.array &&
                buffer.value->GetType().GetUnmangledRawType() == arrayType &&
                buffer.array->type_info().GetUnmangledRawType() == elementType;
        }

        std::string DescribeBuffer(const char* name, const OptionBuffer& buffer)
        {
            return std::string(name) + " (" + buffer.lookup + ", " + Describe(buffer.value) + ")";
        }

        // Read the SkyUI page buffers only after the Papyrus stack returned.
        void ReadPage(Scan& scan, Page& page, const ObjPtr& object)
        {
            const auto pageNumber = FindVariable(object, "_currentPageNum");
            if (!pageNumber || !pageNumber->IsInt() || pageNumber->GetSInt() != page.index + 1 ||
                Text(FindVariable(object, "_currentPage")) != page.name) {
                throw std::runtime_error("Callback did not leave the requested page selected");
            }
            using RawType = RE::BSScript::TypeInfo::RawType;
            auto flagsInfo = ObserveBuffer(object, "_optionFlagsBuf");
            auto labelsInfo = ObserveBuffer(object, "_textBuf");
            auto numbersInfo = ObserveBuffer(object, "_numValueBuf");
            auto statesInfo = ObserveBuffer(object, "_stateOptionMap");
            const auto& flags = flagsInfo.array;
            const auto& labels = labelsInfo.array;
            const auto& numbers = numbersInfo.array;
            const auto& states = statesInfo.array;
            if (!IsArrayOf(flagsInfo, RawType::kIntArray, RawType::kInt) ||
                !IsArrayOf(labelsInfo, RawType::kStringArray, RawType::kString) ||
                !IsArrayOf(numbersInfo, RawType::kFloatArray, RawType::kFloat) ||
                (states && !IsArrayOf(statesInfo, RawType::kStringArray, RawType::kString)) ||
                !AlignedPageBuffers(flags->size(), labels->size(), numbers->size(),
                    states ? std::optional<std::size_t>(states->size()) : std::nullopt, maxSlots)) {
                throw std::runtime_error("SkyUI option buffers unavailable or mismatched: " +
                    DescribeBuffer("_optionFlagsBuf", flagsInfo) + "; " +
                    DescribeBuffer("_textBuf", labelsInfo) + "; " +
                    DescribeBuffer("_numValueBuf", numbersInfo) + "; " +
                    DescribeBuffer("_stateOptionMap", statesInfo));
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
            WriteJson(output, scan.request, !error, error, scan.registry.menus, scan.registry.source, scan.registry.detail);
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
                if (complete && scan.registry.source != "manager_arrays") {
                    Finish("Registered instances captured; full replacement manager roster is unverified");
                    return;
                }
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
                        SKSE::log::info("MCM capture discovered {} registered menus via {}: {}", scan.registry.menus.size(), scan.registry.source, scan.registry.detail.value_or(""));
                        scan.textBytes = scan.registry.textBytes;
                        NextMenu(scan);
                        return;
                    }
                    scan.readinessDetail = !scan.registry.consistent ? scan.registry.detail.value_or("Registration unavailable") :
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
                std::size_t menuOptions = 0;
                for (const auto& page : menu.pages) {
                    menuOptions += page.options.size();
                }
                SKSE::log::info("MCM capture menu {}/{} [{}] {}: {}, {} pages, {} keymaps",
                    scan.menuIndex + 1, scan.registry.menus.size(), menu.script, menu.name,
                    menu.status, menu.pages.size(), menuOptions);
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

    void OnMessage(SKSE::MessagingInterface::Message* message, bool suppressRequests)
    {
        try {
            switch (message->type) {
            case SKSE::MessagingInterface::kPreLoadGame:
                pending.reset();
                if (active) {
                    Abort("New save load interrupted MCM capture");
                }
                if (!suppressRequests) {
                    if (auto request = ReadRequest(); request && Matches(*request, message)) {
                        pending = std::move(request);
                    }
                }
                break;
            case SKSE::MessagingInterface::kPostLoadGame:
                if (auto request = std::exchange(pending, std::nullopt); !suppressRequests && request && message->data &&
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
