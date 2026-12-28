#ifndef NOMINMAX
#define NOMINMAX
#endif

#include "input_query_hooks.h"
#include "input_query_observer.h"
#include "passive_capture.h"

#include <RE/Skyrim.h>
#include <Windows.h>

#include <algorithm>
#include <array>
#include <atomic>
#include <cstring>
#include <intrin.h>
#include <limits>
#include <mutex>

namespace PassiveCapture::InputQueryHooks
{
    namespace {
        using RawType = RE::BSScript::TypeInfo::RawType;
        using Function = RE::BSScript::IFunction;
        using FunctionPtr = RE::BSTSmartPointer<Function>;

        constexpr std::size_t callbackOffset = 0x50;
        constexpr std::size_t signatureOffset = 0x58;
        constexpr std::size_t runSlot = 0x16;
        constexpr std::size_t maxText = 96;
        constexpr std::size_t sampleRate = 128;
        constexpr std::size_t sampleCapacity = 512;
        static_assert(sizeof(RE::BSScript::NF_util::NativeFunctionBase) == callbackOffset);

        // The released SKSE 2.0.20 constructors in 0x4C2CD, 0x4C627 and
        // 0x4C6C9 identify these exact callback, vtable and short-signature
        // fields. The corresponding Run branches at 0x4CBBC, 0x4CAAB and
        // 0x4C8FB prove the x64 callback ABIs, including the hidden result
        // pointer for the returned SDK StringCache::Ref.
        struct Spec
        {
            const char* function;
            const char* detail;
            std::uintptr_t callback;
            std::uintptr_t table;
            std::uintptr_t col;
            std::uintptr_t run;
            std::string_view prefix;
            RawType result;
            std::array<RawType, 2> params;
            std::uint32_t count;
        };

        constexpr std::array specs{
            Spec{"IsKeyPressed", "key_poll_argument", 0x4BA70, 0xEB178, 0x10B150, 0x4CAF0,
                "40534883ec204c8b0593860e008bda", RawType::kBool, {RawType::kInt, RawType::kNone}, 1},
            Spec{"GetMappedKey", "mapped_key_result", 0x4BE00, 0xEB2F8, 0x10B100, 0x4C960,
                "48895c240848896c24104889742418", RawType::kInt, {RawType::kString, RawType::kInt}, 2},
            Spec{"GetMappedControl", "mapped_control_result", 0x4C050, 0xEB3B8, 0x10B0D8, 0x4C840,
                "488974241841564883ec40418bf0", RawType::kString, {RawType::kInt, RawType::kNone}, 1},
        };

        // The three exact vtables share slots 0..0x15. Include the preceding
        // MSVC complete-object locator in each process-lifetime shadow so
        // existing RTTI identity and every other virtual method are preserved.
        constexpr std::array<std::uintptr_t, runSlot> commonSlots{
            0x1E8F0, 0x1CE30, 0x1CE40, 0x1CE50, 0x1CE60, 0x1CE70, 0x1CE80, 0x1CE70,
            0x6050, 0x1CEA0, 0x1CEB0, 0x5B40, 0x1CEC0, 0x1CED0, 0x3710, 0x1CEE0,
            0x1CF00, 0x1CF20, 0x1CF30, 0x1CF50, 0x1CF60, 0x1D150,
        };

        using Table = std::array<void*, runSlot + 2>;
        std::array<Table, specs.size()> shadows{};
        std::array<bool, specs.size()> shadowReady{};
        std::array<std::atomic<void*>, specs.size()> originalCallback{};
        std::array<std::atomic<void*>, specs.size()> originalRun{};
        std::atomic<std::uintptr_t> callerVtable{};
        std::atomic<std::size_t> installed{};
        std::mutex installMutex;

        std::mutex sampleMutex;
        QueryBudget budget(sampleRate, sampleCapacity);
        std::atomic<std::size_t> busy{};

        bool Region(const void* pointer, std::size_t bytes, DWORD allowed, HMODULE owner = nullptr) noexcept
        {
            MEMORY_BASIC_INFORMATION info{};
            if (!pointer || !bytes || !VirtualQuery(pointer, &info, sizeof(info)) ||
                info.State != MEM_COMMIT || (info.Protect & (PAGE_GUARD | PAGE_NOACCESS)) ||
                !(info.Protect & allowed)) return false;
            const auto address = reinterpret_cast<std::uintptr_t>(pointer);
            const auto base = reinterpret_cast<std::uintptr_t>(info.BaseAddress);
            if (address < base || address - base > info.RegionSize || bytes > info.RegionSize - (address - base)) return false;
            return !owner || (info.Type == MEM_IMAGE && info.AllocationBase == owner);
        }

        constexpr DWORD readable = PAGE_READONLY | PAGE_READWRITE | PAGE_WRITECOPY |
            PAGE_EXECUTE_READ | PAGE_EXECUTE_READWRITE | PAGE_EXECUTE_WRITECOPY;
        constexpr DWORD writable = PAGE_READWRITE | PAGE_WRITECOPY;
        constexpr DWORD executable = PAGE_EXECUTE | PAGE_EXECUTE_READ;

        template<class T>
        bool Copy(std::uintptr_t address, T& value) noexcept
        {
            SIZE_T copied{};
            return address && ReadProcessMemory(GetCurrentProcess(), reinterpret_cast<const void*>(address),
                &value, sizeof(value), &copied) && copied == sizeof(value);
        }

        template<class T>
        bool CopyAt(std::uintptr_t address, std::size_t offset, T& value) noexcept
        {
            return address && address <= std::numeric_limits<std::uintptr_t>::max() - offset && Copy(address + offset, value);
        }

        std::optional<std::string> CopyText(const char* source)
        {
            if (!source) return std::string{};
            std::array<char, maxText + 1> text{};
            auto address = reinterpret_cast<std::uintptr_t>(source);
            std::size_t offset{};
            while (offset < text.size()) {
                MEMORY_BASIC_INFORMATION info{};
                if (!VirtualQuery(reinterpret_cast<const void*>(address), &info, sizeof(info)) || info.State != MEM_COMMIT ||
                    (info.Protect & (PAGE_GUARD | PAGE_NOACCESS)) || !(info.Protect & readable)) return std::nullopt;
                const auto start = reinterpret_cast<std::uintptr_t>(info.BaseAddress);
                if (address < start || address - start >= info.RegionSize) return std::nullopt;
                const auto count = std::min(text.size() - offset, static_cast<std::size_t>(info.RegionSize - (address - start)));
                SIZE_T copied{};
                if (!ReadProcessMemory(GetCurrentProcess(), reinterpret_cast<const void*>(address), text.data() + offset,
                    count, &copied) || copied != count) return std::nullopt;
                const auto end = std::find(text.begin() + offset, text.begin() + offset + count, '\0');
                if (end != text.begin() + offset + count) {
                    const auto length = static_cast<int>(end - text.begin());
                    if (length && !MultiByteToWideChar(CP_UTF8, MB_ERR_INVALID_CHARS, text.data(), length, nullptr, 0))
                        return std::nullopt;
                    return std::string(text.data(), length);
                }
                if (address > std::numeric_limits<std::uintptr_t>::max() - count) return std::nullopt;
                address += count;
                offset += count;
            }
            return std::nullopt;
        }

        struct CallFrame
        {
            std::size_t index;
            std::uintptr_t descriptor;
            std::uintptr_t frame;
            std::uint32_t stack;
        };

        thread_local const CallFrame* activeFrame{};

        struct FrameScope
        {
            explicit FrameScope(const CallFrame& frame) noexcept : previous(activeFrame) { activeFrame = &frame; }
            ~FrameScope() { activeFrame = previous; }
            const CallFrame* previous;
        };

        // NativeFunctionBase::MarshallAndDispatch and SKSE VMState/Run
        // share the active StackFrame argument. Require its owningFunction,
        // Stack::top and Stack::stackID to corroborate the running context;
        // inspect only the previous frame if its parent is the same stack.
        // No VM-wide stack lookup, references, retained game pointers or
        // virtual calls to the caller's function object are needed.
        void CopyCaller(QueryEvidence& evidence, std::size_t index)
        {
            if (!activeFrame || activeFrame->index != index) return;
            const auto expectedTable = callerVtable.load(std::memory_order_acquire);
            if (!expectedTable) return;
            struct FrameHead { std::uintptr_t parent, previous, function, objectType; } current{}, previous{};
            struct ScriptHead { std::uintptr_t table, refCount; const char* name; const char* script; } function{};
            static_assert(sizeof(RE::BSScript::StackFrame) == 0x40);
            static_assert(sizeof(RE::BSScript::Stack) == 0xA0);
            static_assert(sizeof(RE::BSScript::Internal::ScriptFunction) == 0x80);
            static_assert(offsetof(RE::BSScript::StackFrame, owningFunction) == 0x10);
            static_assert(offsetof(RE::BSScript::Stack, top) == 0x60);
            static_assert(offsetof(RE::BSScript::Stack, stackID) == 0x80);
            static_assert(offsetof(RE::BSScript::Internal::ScriptFunction, name) == 0x10);
            static_assert(offsetof(RE::BSScript::Internal::ScriptFunction, objName) == 0x18);
            std::uintptr_t top{};
            std::uint32_t stack{};
            if (!Copy(activeFrame->frame, current) || current.function != activeFrame->descriptor ||
                !CopyAt(current.parent, 0x60, top) || top != activeFrame->frame ||
                !CopyAt(current.parent, 0x80, stack) || stack != activeFrame->stack ||
                !current.previous || current.previous == activeFrame->frame ||
                !Copy(current.previous, previous) || previous.parent != current.parent ||
                !Copy(previous.function, function) || function.table != expectedTable) return;
            auto script = CopyText(function.script);
            auto name = CopyText(function.name);
            if (!script || script->empty() || !name || name->empty()) return;
            evidence.callerScript = std::move(*script);
            evidence.callerFunction = std::move(*name);
        }

        template<class ResolveText>
        void Capture(const std::optional<Invocation>& invocation, Query query, std::uint32_t key,
            std::optional<std::uint32_t> device, ResolveText&& resolveText)
        {
            if (!invocation) return;
            const auto index = static_cast<std::size_t>(query);
            {
                std::unique_lock lock(sampleMutex, std::try_to_lock);
                if (!lock.owns_lock()) { ++busy; return; }
                if (!budget.Admit(invocation->generation, query, GetTickCount64())) return;
            }
            QueryEvidence evidence{query, key, resolveText(), device, {}, {}};
            if (query != Query::is_key_pressed && !evidence.control) {
                std::unique_lock lock(sampleMutex, std::try_to_lock);
                if (lock.owns_lock()) budget.Invalid(invocation->generation);
                else ++busy;
                return;
            }
            CopyCaller(evidence, index);
            Event event{Kind::input_query, Operation::query};
            event.declaringScript = "Input";
            event.function = specs[index].function;
            event.detail = specs[index].detail;
            event.rawKey = key;
            event.control = evidence.control;
            event.queryDevice = device;
            if (!evidence.callerScript.empty() && !evidence.callerFunction.empty()) {
                event.callerScript = evidence.callerScript;
                event.callerFunction = evidence.callerFunction;
            }
            {
                std::unique_lock lock(sampleMutex, std::try_to_lock);
                if (!lock.owns_lock()) { ++busy; return; }
                if (!budget.Record(invocation->generation, evidence)) return;
            }
            // Do not hold the sampler mutex while entering the lifecycle.
            PassiveCapture::PublishInvocation(*invocation, std::move(event));
        }

        template<std::size_t Index>
        bool Run(void* descriptor, void* base, void* vm, std::uint32_t stack, void* result, const void* frame)
        {
            const auto original = reinterpret_cast<bool(*)(void*, void*, void*, std::uint32_t, void*, const void*)>(
                originalRun[Index].load(std::memory_order_acquire));
            const CallFrame current{Index, reinterpret_cast<std::uintptr_t>(descriptor),
                reinterpret_cast<std::uintptr_t>(frame), stack};
            const FrameScope scope(current);
            return original(descriptor, base, vm, stack, result, frame);
        }

        // A by-value SDK StringCache::Ref argument occupies one register.
        // The GetMappedControl return uses caller-provided output storage;
        // preserve both that storage and the exact returned RAX pointer.
        struct FixedString { const char* data; };
        static_assert(sizeof(FixedString) == sizeof(void*) && std::is_trivially_copyable_v<FixedString>);

        bool IsKeyPressed(void* base, std::uint32_t key)
        {
            const auto original = reinterpret_cast<bool(*)(void*, std::uint32_t)>(
                originalCallback[0].load(std::memory_order_acquire));
            const auto invocation = PassiveCapture::BeginInvocation();
            return ForwardQuery([&] { return original(base, key); }, [&](bool) {
                Capture(invocation, Query::is_key_pressed, key, {}, [] { return std::optional<std::string>{}; });
            });
        }

        std::int32_t GetMappedKey(void* base, FixedString name, std::uint32_t device)
        {
            const auto original = reinterpret_cast<std::int32_t(*)(void*, FixedString, std::uint32_t)>(
                originalCallback[1].load(std::memory_order_acquire));
            const auto invocation = PassiveCapture::BeginInvocation();
            return ForwardQuery([&] { return original(base, name, device); }, [&](std::int32_t result) {
                Capture(invocation, Query::get_mapped_key, static_cast<std::uint32_t>(result), device,
                    [&] { return CopyText(name.data); });
            });
        }

        FixedString* GetMappedControl(FixedString* output, void* base, std::int32_t key)
        {
            const auto original = reinterpret_cast<FixedString*(*)(FixedString*, void*, std::int32_t)>(
                originalCallback[2].load(std::memory_order_acquire));
            const auto invocation = PassiveCapture::BeginInvocation();
            return ForwardQuery([&] { return original(output, base, key); }, [&](FixedString* result) {
                Capture(invocation, Query::get_mapped_control, static_cast<std::uint32_t>(key), {}, [&]() -> std::optional<std::string> {
                    FixedString text{};
                    if (!Copy(reinterpret_cast<std::uintptr_t>(result), text)) return std::nullopt;
                    return CopyText(text.data);
                });
            });
        }

        const std::array<void*, specs.size()> callbackWrappers{
            reinterpret_cast<void*>(&IsKeyPressed), reinterpret_cast<void*>(&GetMappedKey), reinterpret_cast<void*>(&GetMappedControl)
        };
        const std::array<void*, specs.size()> runWrappers{
            reinterpret_cast<void*>(&Run<0>), reinterpret_cast<void*>(&Run<1>), reinterpret_cast<void*>(&Run<2>)
        };

        void* Address(std::uintptr_t module, std::uintptr_t rva) noexcept
        {
            return reinterpret_cast<void*>(module + rva);
        }

        bool Prefix(std::uintptr_t module, std::uintptr_t rva, std::string_view expected)
        {
            auto* pointer = Address(module, rva);
            const auto length = expected.size() / 2;
            if (!Region(pointer, length, executable, reinterpret_cast<HMODULE>(module))) return false;
            const auto* data = static_cast<const unsigned char*>(pointer);
            constexpr std::string_view hex = "0123456789abcdef";
            for (std::size_t i = 0; i < length; ++i) {
                if (expected[i * 2] != hex[data[i] >> 4] || expected[i * 2 + 1] != hex[data[i] & 15]) return false;
            }
            return true;
        }

        // Return the failing guard name, if any; keep every original ABI
        // requirement in force while making unavailable hooks diagnosable.
        std::string_view TableFailure(std::uintptr_t module, std::size_t index)
        {
            const auto& spec = specs[index];
            auto* table = static_cast<void**>(Address(module, spec.table));
            const auto owner = reinterpret_cast<HMODULE>(module);
            if (!Region(table - 1, sizeof(Table), readable, owner)) return "vtable_region";
            if (table[-1] != Address(module, spec.col)) return "rtti_locator";
            if (table[runSlot] != Address(module, spec.run)) return "run_slot";
            for (std::size_t slot = 0; slot < commonSlots.size(); ++slot) {
                if (table[slot] != Address(module, commonSlots[slot])) return "other_slot_address";
                if (!Region(table[slot], 1, executable, owner)) {
                    SKSE::log::warn("Passive Papyrus Input {}: vtable slot {} is outside the expected executable region",
                        spec.function, slot);
                    return "other_slot_region";
                }
            }
            struct MetadataPrefix { std::uintptr_t address; std::string_view bytes; };
            constexpr std::array metadata{
                MetadataPrefix{0x1CE30, "488d4110c3cccccccccccccccccccccc"},
                MetadataPrefix{0x1CE40, "488d4118c3cccccccccccccccccccccc"},
                MetadataPrefix{0x1CE60, "488b4128488902488bc2c3cccccccccc"},
                MetadataPrefix{0x1CE70, "0fb7413ac3cccccccccccccccccccccc"},
                MetadataPrefix{0x1CE80, "488b0551731100480570062501488905"},
                MetadataPrefix{0x6050, "b001c3cccccccccccccccccccccccccc"},
                MetadataPrefix{0x1CEA0, "0fb64140c3cccccccccccccccccccccc"},
                MetadataPrefix{0x1D150, "48837950000f95c0c3cccccccccccccc"},
            };
            if (!Prefix(module, spec.run, "48895c240848896c24104889742418")) return "run_prefix";
            if (!Prefix(module, spec.callback, spec.prefix)) return "callback_prefix";
            if (!std::all_of(metadata.begin(), metadata.end(), [&](const auto& check) {
                return Prefix(module, check.address, check.bytes);
            })) return "metadata_prefix";
            return {};
        }

        // CommonLib 3.6.0's BSSpinLock::Lock/Unlock use the owner/count pair
        // at +0/+4. Only attempt the uncontended acquire; a busy native lock
        // leaves the optional hook unavailable rather than spinning at boot.
        struct NativeTypeLock
        {
            volatile LONG owner;
            volatile LONG count;
        };
        static_assert(sizeof(NativeTypeLock) == sizeof(RE::BSSpinLock));

        class TryTypeLock
        {
        public:
            explicit TryTypeLock(NativeTypeLock& lock) noexcept : lock_(lock)
            {
                acquired_ = InterlockedCompareExchange(&lock_.count, 1, 0) == 0;
                if (acquired_) {
                    lock_.owner = static_cast<LONG>(GetCurrentThreadId());
                    _mm_sfence();
                }
            }
            ~TryTypeLock()
            {
                if (acquired_) {
                    lock_.owner = 0;
                    _mm_mfence();
                    InterlockedCompareExchange(&lock_.count, 0, 1);
                }
            }
            TryTypeLock(const TryTypeLock&) = delete;
            TryTypeLock& operator=(const TryTypeLock&) = delete;
            bool Acquired() const noexcept { return acquired_; }

        private:
            NativeTypeLock& lock_;
            bool acquired_{};
        };

        // The exact SE VirtualMachine map is the stable registration storage
        // at this synchronous SKSE callback. The linked-only no-load accessor
        // can reject an existing unlinked Input class. A read-only fallback
        // copies its bounded BSTScatterTable under the native type-info lock;
        // it neither forces class linking nor calls engine lookup functions.
        struct NativeTypeMap
        {
            std::array<std::uint8_t, 0xC> padding;
            std::uint32_t capacity;
            std::uint32_t free;
            std::uint32_t good;
            std::uintptr_t sentinel;
            std::uint64_t allocatorPadding;
            std::uintptr_t entries;
        };
        using InternalVM = RE::BSScript::Internal::VirtualMachine;
        static_assert(offsetof(InternalVM, typeInfoLock) == 0xC0);
        static_assert(offsetof(InternalVM, objectTypeMap) == 0x158);
        static_assert(sizeof(NativeTypeMap) == sizeof(InternalVM::objectTypeMap));
        static_assert(sizeof(NativeTypeEntry) == 0x18);

        RE::BSTSmartPointer<RE::BSScript::ObjectTypeInfo> FindRegisteredType(RE::BSScript::IVirtualMachine& vm,
            const RE::BSFixedString& name, std::optional<TryTypeLock>& heldLock)
        {
            const auto base = reinterpret_cast<std::uintptr_t>(&vm);
            REL::Relocation<std::uintptr_t> expected{InternalVM::VTABLE[0]};
            std::uintptr_t actual{};
            if (!Copy(base, actual) || actual != expected.address() ||
                !Region(reinterpret_cast<const void*>(actual), sizeof(void*), readable, GetModuleHandleW(nullptr))) return {};
            auto* internal = static_cast<InternalVM*>(&vm);
            auto* native = reinterpret_cast<NativeTypeLock*>(&internal->typeInfoLock);
            if (!Region(native, sizeof(*native), writable)) return {};
            heldLock.emplace(*native);
            if (!heldLock->Acquired()) return {};

            NativeTypeMap header{};
            constexpr std::size_t maxTypeCapacity = 65536;
            if (!CopyAt(base, 0x158, header) || !header.capacity || header.capacity > maxTypeCapacity ||
                (header.capacity & (header.capacity - 1)) || header.free > header.capacity ||
                !header.sentinel || !header.entries) return {};
            std::vector<NativeTypeEntry> entries(header.capacity);
            SIZE_T copied{};
            const auto bytes = entries.size() * sizeof(NativeTypeEntry);
            if (!ReadProcessMemory(GetCurrentProcess(), reinterpret_cast<const void*>(header.entries),
                entries.data(), bytes, &copied) || copied != bytes) return {};
            const auto key = reinterpret_cast<std::uintptr_t>(name.c_str());
            const auto pointer = FindExistingType(entries, key, header.capacity - header.free);
            auto* type = reinterpret_cast<RE::BSScript::ObjectTypeInfo*>(pointer);
            std::uintptr_t actualName{};
            std::uint32_t refCount{};
            if (!Region(type, sizeof(*type), writable) || !Copy(pointer, refCount) || !refCount ||
                !CopyAt(pointer, 0x08, actualName) || actualName != key) return {};
            return RE::BSTSmartPointer<RE::BSScript::ObjectTypeInfo>(type);
        }

        std::array<FunctionPtr, specs.size()> Find(RE::BSScript::IVirtualMachine& vm, std::uintptr_t module)
        {
            std::array<FunctionPtr, specs.size()> found;
            std::array<bool, specs.size()> ambiguous{};
            // Intern only the fixed names before holding any VM lock.
            const RE::BSFixedString input("Input");
            const std::array functionNames{
                RE::BSFixedString(specs[0].function), RE::BSFixedString(specs[1].function), RE::BSFixedString(specs[2].function)
            };
            std::optional<TryTypeLock> heldLock;
            RE::BSTSmartPointer<RE::BSScript::ObjectTypeInfo> type;
            if (!vm.GetScriptObjectTypeNoLoad(input, type) || !type) {
                type = FindRegisteredType(vm, input, heldLock);
                if (!type) {
                    SKSE::log::info("Passive Papyrus Input discovery: registered class unavailable without linking");
                    return {};
                }
                SKSE::log::info("Passive Papyrus Input discovery: registered class found without linking");
            }
            std::size_t inspected{}, matched{};
            const auto inspect = [&](const FunctionPtr& function) {
                ++inspected;
                if (!function || !Region(function.get(), signatureOffset + 1, readable)) return;
                void** table{};
                std::memcpy(&table, function.get(), sizeof(table));
                for (std::size_t index = 0; index < specs.size(); ++index) {
                    if (table != Address(module, specs[index].table) &&
                        (!shadowReady[index] || table != shadows[index].data() + 1)) continue;
                    ++matched;
                    if (!TableFailure(module, index).empty() || function->GetName() != functionNames[index]) continue;
                    if (found[index]) ambiguous[index] = true;
                    found[index] = function;
                }
            };
            using LinkState = RE::BSScript::ObjectTypeInfo::LinkValidState;
            SKSE::log::info("Passive Papyrus Input discovery: link state={}, globals={}, members={}",
                static_cast<unsigned>(type->linkedValid), type->GetNumGlobalFuncs(), type->GetNumMemberFuncs());
            if (type->linkedValid == LinkState::kNotLinked) {
                std::set<const void*> visited;
                for (auto* node = type->GetUnlinkedFunctionIter(); node; node = node->next) {
                    if (visited.size() >= 128 || !Region(node, sizeof(*node), readable) || !visited.insert(node).second) {
                        SKSE::log::warn("Passive Papyrus Input discovery: invalid or oversized unlinked list");
                        return {};
                    }
                    inspect(node->func);
                }
            } else if (type->linkedValid == LinkState::kLinkedValid) {
                const auto count = type->GetNumGlobalFuncs();
                const auto memberCount = type->GetNumMemberFuncs();
                const auto* functions = type->data ? type->GetGlobalFuncIter() : nullptr;
                const auto* members = type->data ? type->GetMemberFuncIter() : nullptr;
                if (count + memberCount > 128 || (count && !Region(functions, count * sizeof(*functions), readable)) ||
                    (memberCount && !Region(members, memberCount * sizeof(*members), readable))) {
                    SKSE::log::warn("Passive Papyrus Input discovery: invalid or oversized linked function spans");
                    return {};
                }
                for (std::size_t i = 0; i < count; ++i) inspect(functions[i].func);
                // A native static descriptor is still required to pass all
                // exact metadata checks. Inspect the bounded member span too
                // so placement cannot silently hide a registered descriptor.
                for (std::size_t i = 0; i < memberCount; ++i) inspect(members[i].func);
            } else {
                SKSE::log::warn("Passive Papyrus Input discovery: class linking or invalid");
                return {};
            }
            for (std::size_t i = 0; i < found.size(); ++i) if (ambiguous[i]) found[i].reset();
            const auto unique = std::count_if(found.begin(), found.end(), [](const auto& function) {
                return static_cast<bool>(function);
            });
            SKSE::log::info("Passive Papyrus Input discovery: inspected={}, matching vtables={}, unique descriptors={}",
                inspected, matched, unique);
            return found;
        }

        std::string_view InstallOne(std::uintptr_t module, std::size_t index, Function* function)
        {
            if (const auto failure = TableFailure(module, index); !failure.empty()) return failure;
            if (!function) return "descriptor_unavailable_or_ambiguous";
            if (!Region(function, signatureOffset + 1, writable)) return "descriptor_storage";
            const auto& spec = specs[index];
            auto* bytes = reinterpret_cast<unsigned char*>(function);
            auto* originalTable = static_cast<void**>(Address(module, spec.table));
            auto* original = Address(module, spec.callback);
            auto* tableSlot = reinterpret_cast<void* volatile*>(bytes);
            auto* callbackSlot = reinterpret_cast<void* volatile*>(bytes + callbackOffset);
            if (reinterpret_cast<std::uintptr_t>(bytes) % alignof(void*) || bytes[signatureOffset]) return "descriptor_signature";
            if (shadowReady[index] && *tableSlot == shadows[index].data() + 1 && *callbackSlot == callbackWrappers[index]) return {};
            if (*tableSlot != originalTable || *callbackSlot != original) return "callback_or_vtable_already_modified";
            if (function->GetName() != RE::BSFixedString(spec.function) ||
                function->GetObjectTypeName() != RE::BSFixedString("Input")) return "descriptor_name";
            if (!function->GetIsNative() || !function->GetIsStatic()) return "descriptor_static_native_flags";
            if (function->GetParamCount() != spec.count) return "descriptor_parameter_count";
            if (function->GetReturnType().GetUnmangledRawType() != spec.result) return "descriptor_return_type";
            for (std::uint32_t i = 0; i < spec.count; ++i) {
                RE::BSFixedString name;
                RE::BSScript::TypeInfo type;
                function->GetParam(i, name, type);
                if (type.GetUnmangledRawType() != spec.params[i]) return "descriptor_parameter_type";
            }

            if (!shadowReady[index]) {
                std::copy_n(originalTable - 1, shadows[index].size(), shadows[index].begin());
                shadows[index][runSlot + 1] = runWrappers[index];
                shadowReady[index] = true;
            }
            originalRun[index].store(Address(module, spec.run), std::memory_order_release);
            originalCallback[index].store(original, std::memory_order_release);
            auto* shadow = shadows[index].data() + 1;
            if (InterlockedCompareExchangePointer(tableSlot, shadow, originalTable) != originalTable) return "vtable_swap_race";
            // These swaps are independently safe if a query runs between
            // them: Run forwards the original short callback, and the callback
            // wrapper remains callable with a missing frame context.
            if (InterlockedCompareExchangePointer(callbackSlot, callbackWrappers[index], original) != original) {
                InterlockedCompareExchangePointer(tableSlot, originalTable, shadow);
                return "callback_swap_race";
            }
            return {};
        }
    }

    void Install(RE::BSScript::IVirtualMachine* vm, std::uintptr_t verifiedModule) noexcept
    {
        if (!vm || !verifiedModule) return;
        std::lock_guard lock(installMutex);
        std::size_t count{};
        try {
            REL::Relocation<std::uintptr_t> table{RE::VTABLE_BSScript__Internal__ScriptFunction[0]};
            if (Region(reinterpret_cast<const void*>(table.address()), sizeof(void*), readable, GetModuleHandleW(nullptr)))
                callerVtable.store(table.address(), std::memory_order_release);
        } catch (...) {
            // The query's numeric/string arguments still have independently
            // proven SDK ABIs. An unavailable script caller table should
            // leave attribution absent, never prevent callback installation.
            SKSE::log::warn("Passive Papyrus Input caller vtable unavailable");
        }
        try {
            const auto functions = Find(*vm, verifiedModule);
            for (std::size_t index = 0; index < functions.size(); ++index) {
                const auto failure = InstallOne(verifiedModule, index, functions[index].get());
                if (failure.empty()) ++count;
                SKSE::log::info("Passive Papyrus Input descriptor {}: {}", specs[index].function,
                    failure.empty() ? "installed" : failure);
            }
        } catch (...) {
            SKSE::log::error("Passive Papyrus Input bootstrap interrupted");
        }
        installed.store(count, std::memory_order_release);
        SKSE::log::info("Passive Papyrus Input bootstrap: {}/{} query callbacks installed", count, specs.size());
    }

    void BeginLoad(std::uint64_t generation) noexcept
    {
        std::lock_guard lock(sampleMutex);
        budget.BeginLoad(generation);
        busy.store(0, std::memory_order_relaxed);
    }

    Capability Snapshot(std::size_t reportRows)
    {
        std::lock_guard lock(sampleMutex);
        const auto count = installed.load(std::memory_order_acquire);
        const auto stats = budget.Counts();
        const auto contended = busy.load(std::memory_order_relaxed);
        const auto status = !count ? "unavailable" : count != specs.size() || stats.throttled || stats.limit ||
            stats.invalid || contended || reportRows != stats.recorded ? "partial" : "observed";
        return {"input_query", status, "Papyrus native queries " + std::to_string(count) + "/3; sampler unique=" +
            std::to_string(stats.recorded) + "; report_rows=" + std::to_string(reportRows) + "; caller=" +
            std::to_string(stats.attributed) + "; duplicates=" +
            std::to_string(stats.duplicate) + "; throttled=" + std::to_string(stats.throttled) + "; capacity=" +
            std::to_string(stats.limit) + "; invalid=" + std::to_string(stats.invalid) + "; busy=" + std::to_string(contended) +
            "; bounds=" + std::to_string(sampleRate) + "/second/API, " + std::to_string(sampleCapacity) +
            "/load; evidence is sampled queries"};
    }
}
