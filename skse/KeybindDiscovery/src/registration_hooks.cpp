#include "registration_hooks.h"
#include "passive_capture.h"
#include "registration_observer.h"
#include "input_query_hooks.h"

#include <RE/Skyrim.h>
#include <Windows.h>
#include <bcrypt.h>

#include <algorithm>
#include <array>
#include <atomic>
#include <cstring>
#include <filesystem>
#include <fstream>
#include <type_traits>

namespace PassiveCapture::RegistrationHooks
{
    namespace {
        // SKSE 2.0.20's PapyrusNativeFunctions.h defines a callback
        // field following the 0x50-byte base. The exact released DLL's
        // constructors write [this+0x50] and [this+0x58]; the nine native
        // Run implementations load those same fields. This contract does
        // not use CommonLib's separate templated NativeFunction object.
        constexpr std::size_t callbackOffset = 0x50;
        constexpr std::size_t longSignatureOffset = 0x58;
        constexpr std::size_t runSlot = 0x16;
        constexpr std::size_t hasStubSlot = 0x15;
        constexpr std::uintptr_t hasStubRva = 0x1D150;
        constexpr std::uintptr_t getNameRva = 0x1CE30;
        static_assert(sizeof(RE::BSScript::NF_util::NativeFunctionBase) == callbackOffset);

        // The released SDK's StringCache::Ref (GameTypes.h:125-165)
        // is an eight-byte, trivially copied pointer passed by value.
        // CommonLib's owning BSFixedString has a different C++ ABI.
        struct FixedString
        {
            const char* data;
        };
        static_assert(sizeof(FixedString) == sizeof(void*) && std::is_trivially_copyable_v<FixedString>);

        struct Spec
        {
            const char* script;
            const char* function;
            Operation operation;
            std::uintptr_t callback;
            std::uintptr_t vtable;
            std::uintptr_t run;
            std::string_view prefix;
        };

        // Match the constructor LEA references and the actual Run
        // implementations in the unmodified 2.0.20 x64 release image.
        constexpr std::array specs{
            Spec{"Form", "RegisterForKey", Operation::register_key, 0x3BCA0, 0xE7D98, 0x3EF00, "4885c9743189542410534883ec30488b"},
            Spec{"Form", "UnregisterForKey", Operation::unregister_key, 0x3BCE0, 0xE7D98, 0x3EF00, "4885c9743189542410534883ec20488b"},
            Spec{"Form", "UnregisterForAllKeys", Operation::unregister_all_keys, 0x3BD20, 0xE8098, 0x3E9D0, "4885c90f8444010000564883ec30488b"},
            Spec{"Form", "RegisterForControl", Operation::register_control, 0x3BE70, 0xE7B58, 0x3F200, "4885c974324889542410534883ec3048"},
            Spec{"Form", "UnregisterForControl", Operation::unregister_control, 0x3BEB0, 0xE7B58, 0x3F200, "4885c974324889542410534883ec2048"},
            Spec{"Form", "UnregisterForAllControls", Operation::unregister_all_controls, 0x3BEF0, 0xE8098, 0x3E9D0, "4885c97427534883ec20488b01488bd9"},
            Spec{"Alias", "RegisterForKey", Operation::register_key, 0x28C20, 0xE2848, 0x2A9A0, "4885c97420895424104883ec384c8bc9"},
            Spec{"Alias", "UnregisterForKey", Operation::unregister_key, 0x28C50, 0xE2848, 0x2A9A0, "4885c97420895424104883ec284c8bc9"},
            Spec{"Alias", "UnregisterForAllKeys", Operation::unregister_all_keys, 0x28C80, 0xE2908, 0x2A8F0, "4885c90f842f010000534883ec30488b"},
            Spec{"Alias", "RegisterForControl", Operation::register_control, 0x28DC0, 0xE29C8, 0x2A7A0, "4885c9742148895424104883ec384c8b"},
            Spec{"Alias", "UnregisterForControl", Operation::unregister_control, 0x28DF0, 0xE29C8, 0x2A7A0, "4885c9742148895424104883ec284c8b"},
            Spec{"Alias", "UnregisterForAllControls", Operation::unregister_all_controls, 0x28E20, 0xE2908, 0x2A8F0, "4885c9740f4c8bc1488d0d89c11000e9"},
            Spec{"ActiveMagicEffect", "RegisterForKey", Operation::register_key, 0x1C530, 0xDF508, 0x1E710, "4885c97420895424104883ec384c8bc9"},
            Spec{"ActiveMagicEffect", "UnregisterForKey", Operation::unregister_key, 0x1C560, 0xDF508, 0x1E710, "4885c97420895424104883ec284c8bc9"},
            Spec{"ActiveMagicEffect", "UnregisterForAllKeys", Operation::unregister_all_keys, 0x1C590, 0xDF5C8, 0x1E660, "4885c90f842f010000534883ec30488b"},
            Spec{"ActiveMagicEffect", "RegisterForControl", Operation::register_control, 0x1C6D0, 0xDF688, 0x1E510, "4885c9742148895424104883ec384c8b"},
            Spec{"ActiveMagicEffect", "UnregisterForControl", Operation::unregister_control, 0x1C700, 0xDF688, 0x1E510, "4885c9742148895424104883ec284c8b"},
            Spec{"ActiveMagicEffect", "UnregisterForAllControls", Operation::unregister_all_controls, 0x1C730, 0xDF5C8, 0x1E660, "4885c9740f4c8bc1488d0d79881100e9"},
        };

        std::array<std::atomic<void*>, specs.size()> originals{};
        HMODULE skseModule{};
        std::atomic<std::uintptr_t> verifiedModule{};
        std::mutex inventoryMutex;
        Inventory inventory;

        template<class Receiver>
        void ReceiverIdentity(Event& event, Receiver* receiver)
        {
            event.receiverPresent = receiver != nullptr;
            if (!receiver) return;
            if constexpr (std::is_same_v<Receiver, RE::TESForm>) {
                // This native callback is already using a live TESForm.
                // Read the scalar form ID, never claim it is a VM handle.
                event.receiverFormId = receiver->GetFormID();
            } else if constexpr (std::is_same_v<Receiver, RE::BGSBaseAlias>) {
                // Alias ID is scoped to the (unknown) quest. The owner
                // pointer's lifetime is not established by this callback.
                event.receiverAliasId = receiver->aliasID;
            }
        }

        struct Prepared
        {
            Invocation invocation;
            Event event;
        };

        template<std::size_t Index, class Receiver, class... Args>
        void Observe(Receiver* receiver, Args... args)
        {
            const auto original = reinterpret_cast<void(*)(Receiver*, Args...)>(
                originals[Index].load(std::memory_order_acquire));
            auto invocation = PassiveCapture::BeginInvocation();
            ForwardObserved(
                [&]() -> std::optional<Prepared> {
                    if (!invocation) return std::nullopt;
                    try {
                        Event event{Kind::registration_change, specs[Index].operation};
                        event.declaringScript = specs[Index].script;
                        event.function = specs[Index].function;
                        event.detail = "native callback forwarded; mutation unverified";
                        ReceiverIdentity(event, receiver);
                        if constexpr (sizeof...(args) == 1) {
                            auto copy = [&](auto argument) {
                                if constexpr (std::is_same_v<decltype(argument), std::uint32_t>) {
                                    event.rawKey = argument;
                                } else {
                                    // The SDK owns the string throughout
                                    // this naturally invoked callback.
                                    const auto length = argument.data ? strnlen_s(argument.data, 257) : 0;
                                    if (length > 256) return false;
                                    if (length && !MultiByteToWideChar(CP_UTF8, MB_ERR_INVALID_CHARS, argument.data,
                                        static_cast<int>(length), nullptr, 0)) return false;
                                    event.control = argument.data ? std::string(argument.data, length) : std::string{};
                                }
                                return true;
                            };
                            if (!(copy(args) && ...)) {
                                PassiveCapture::DropInvocation(*invocation);
                                return std::nullopt;
                            }
                        }
                        return Prepared{*invocation, std::move(event)};
                    } catch (...) {
                        PassiveCapture::DropInvocation(*invocation);
                        return std::nullopt;
                    }
                },
                [&] { original(receiver, args...); },
                [](Prepared ready) { PassiveCapture::PublishInvocation(ready.invocation, std::move(ready.event)); });
        }

        // Each replacement is the exact short callback signature used
        // for its SDK template specialization.
        const std::array<void*, specs.size()> replacements{
            reinterpret_cast<void*>(&Observe<0, RE::TESForm, std::uint32_t>),
            reinterpret_cast<void*>(&Observe<1, RE::TESForm, std::uint32_t>),
            reinterpret_cast<void*>(&Observe<2, RE::TESForm>),
            reinterpret_cast<void*>(&Observe<3, RE::TESForm, FixedString>),
            reinterpret_cast<void*>(&Observe<4, RE::TESForm, FixedString>),
            reinterpret_cast<void*>(&Observe<5, RE::TESForm>),
            reinterpret_cast<void*>(&Observe<6, RE::BGSBaseAlias, std::uint32_t>),
            reinterpret_cast<void*>(&Observe<7, RE::BGSBaseAlias, std::uint32_t>),
            reinterpret_cast<void*>(&Observe<8, RE::BGSBaseAlias>),
            reinterpret_cast<void*>(&Observe<9, RE::BGSBaseAlias, FixedString>),
            reinterpret_cast<void*>(&Observe<10, RE::BGSBaseAlias, FixedString>),
            reinterpret_cast<void*>(&Observe<11, RE::BGSBaseAlias>),
            reinterpret_cast<void*>(&Observe<12, RE::ActiveEffect, std::uint32_t>),
            reinterpret_cast<void*>(&Observe<13, RE::ActiveEffect, std::uint32_t>),
            reinterpret_cast<void*>(&Observe<14, RE::ActiveEffect>),
            reinterpret_cast<void*>(&Observe<15, RE::ActiveEffect, FixedString>),
            reinterpret_cast<void*>(&Observe<16, RE::ActiveEffect, FixedString>),
            reinterpret_cast<void*>(&Observe<17, RE::ActiveEffect>),
        };

        bool Region(const void* pointer, std::size_t bytes, DWORD allowed, HMODULE owner = nullptr) noexcept
        {
            MEMORY_BASIC_INFORMATION info{};
            if (!pointer || !bytes || !VirtualQuery(pointer, &info, sizeof(info)) ||
                info.State != MEM_COMMIT || (info.Protect & (PAGE_GUARD | PAGE_NOACCESS)) ||
                !(info.Protect & allowed)) {
                return false;
            }
            const auto address = reinterpret_cast<std::uintptr_t>(pointer);
            const auto base = reinterpret_cast<std::uintptr_t>(info.BaseAddress);
            if (address < base || address - base > info.RegionSize || bytes > info.RegionSize - (address - base)) {
                return false;
            }
            return !owner || (info.Type == MEM_IMAGE && info.AllocationBase == owner);
        }

        constexpr DWORD readable = PAGE_READONLY | PAGE_READWRITE | PAGE_WRITECOPY |
            PAGE_EXECUTE_READ | PAGE_EXECUTE_READWRITE | PAGE_EXECUTE_WRITECOPY;
        constexpr DWORD writable = PAGE_READWRITE | PAGE_WRITECOPY;
        constexpr DWORD executable = PAGE_EXECUTE | PAGE_EXECUTE_READ;

        void* Address(std::uintptr_t rva) noexcept
        {
            return reinterpret_cast<void*>(reinterpret_cast<std::uintptr_t>(skseModule) + rva);
        }

        bool Prefix(const void* pointer, std::string_view expected)
        {
            const auto length = expected.size() / 2;
            if (!Region(pointer, length, executable, skseModule)) return false;
            const auto* data = static_cast<const unsigned char*>(pointer);
            for (std::size_t i = 0; i < length; ++i) {
                constexpr std::string_view digits = "0123456789abcdef";
                if (expected[i * 2] != digits[data[i] >> 4] ||
                    expected[i * 2 + 1] != digits[data[i] & 15]) return false;
            }
            return true;
        }

        bool ExactModule()
        {
            skseModule = GetModuleHandleW(L"skse64_1_5_97.dll");
            std::wstring path(32768, L'\0');
            const auto length = skseModule ? GetModuleFileNameW(skseModule, path.data(),
                static_cast<DWORD>(path.size())) : 0;
            if (!length || length >= path.size()) return false;
            path.resize(length);
            const std::filesystem::path file(path);
            constexpr auto maximumDllSize = 16 * 1024 * 1024;
            const auto size = std::filesystem::file_size(file);
            if (!size || size > maximumDllSize) return false;
            std::vector<unsigned char> bytes(static_cast<std::size_t>(size));
            std::ifstream input(file, std::ios::binary);
            if (!input.read(reinterpret_cast<char*>(bytes.data()), static_cast<std::streamsize>(bytes.size())) ||
                input.peek() != std::char_traits<char>::eof()) return false;

            // SHA-256 of the official SKSE 2.0.20 distribution image,
            // independently compared against the installed NAC DLL.
            constexpr std::array<unsigned char, 32> expected{
                0x20, 0x62, 0x7f, 0x8f, 0x5a, 0x16, 0xf8, 0x68,
                0xa0, 0xb5, 0x9d, 0xf5, 0x63, 0x9c, 0x5d, 0x9a,
                0x7b, 0xa2, 0x5d, 0x1c, 0x0a, 0xae, 0x14, 0xb9,
                0x79, 0xb5, 0xa8, 0x32, 0xc5, 0xba, 0x10, 0x44,
            };
            std::array<unsigned char, 32> digest{};
            BCRYPT_ALG_HANDLE algorithm{};
            BCRYPT_HASH_HANDLE hash{};
            const auto opened = BCryptOpenAlgorithmProvider(&algorithm, BCRYPT_SHA256_ALGORITHM, nullptr, 0) >= 0;
            const auto created = opened && BCryptCreateHash(algorithm, &hash, nullptr, 0, nullptr, 0, 0) >= 0;
            const auto finished = created && BCryptHashData(hash, bytes.data(), static_cast<ULONG>(bytes.size()), 0) >= 0 &&
                BCryptFinishHash(hash, digest.data(), static_cast<ULONG>(digest.size()), 0) >= 0;
            if (hash) BCryptDestroyHash(hash);
            if (algorithm) BCryptCloseAlgorithmProvider(algorithm, 0);
            return finished && digest == expected;
        }

        // The source-proven SKSE registration hook executes all SDK
        // native registrations before invoking registered plugin callbacks.
        // At this boundary a class may still hold its unlinked descriptor
        // list; do not force a link or inspect a class mid-link.
        using Function = RE::BSScript::IFunction;
        using FunctionPtr = RE::BSTSmartPointer<Function>;
        std::array<FunctionPtr, 6> FindFunctions(RE::BSScript::IVirtualMachine& vm, std::size_t first)
        {
            std::array<FunctionPtr, 6> result;
            std::array<bool, 6> ambiguous{};
            RE::BSTSmartPointer<RE::BSScript::ObjectTypeInfo> type;
            if (!vm.GetScriptObjectTypeNoLoad(RE::BSFixedString(specs[first].script), type) || !type) return {};
            const auto inspect = [&](const FunctionPtr& function) {
                if (!function || !Region(function.get(), longSignatureOffset + 1, readable)) return;
                void** vtable{};
                std::memcpy(&vtable, function.get(), sizeof(vtable));
                // Restrict the discovery call itself to the known SDK
                // templates for this class; modified/foreign descriptors
                // are unavailable rather than virtually dispatched here.
                const bool expected = std::any_of(specs.begin() + first, specs.begin() + first + 6,
                    [&](const Spec& spec) { return vtable == Address(spec.vtable); });
                if (!expected || !Region(vtable, 2 * sizeof(void*), readable, skseModule) ||
                    vtable[1] != Address(getNameRva) ||
                    !Prefix(Address(getNameRva), "488d4110c3cccccccccccccccccccccc")) return;
                for (std::size_t i = 0; i < result.size(); ++i) {
                    if (function->GetName() == RE::BSFixedString(specs[first + i].function)) {
                        if (result[i]) ambiguous[i] = true;
                        result[i] = function;
                    }
                }
            };
            using LinkState = RE::BSScript::ObjectTypeInfo::LinkValidState;
            if (type->linkedValid == LinkState::kNotLinked) {
                std::set<const void*> visited;
                for (auto* node = type->GetUnlinkedFunctionIter(); node; node = node->next) {
                    if (visited.size() >= 2048 || !Region(node, sizeof(*node), readable) ||
                        !visited.insert(node).second) return {};
                    inspect(node->func);
                }
            } else if (type->linkedValid == LinkState::kLinkedValid) {
                const auto count = type->GetNumMemberFuncs();
                const auto* functions = type->data ? type->GetMemberFuncIter() : nullptr;
                if (count > 2048 || (count && !Region(functions, count * sizeof(*functions), readable))) return {};
                for (std::size_t i = 0; i < count; ++i) inspect(functions[i].func);
            } else {
                return {};
            }
            for (std::size_t i = 0; i < result.size(); ++i) {
                if (ambiguous[i]) result[i].reset();
            }
            return result;
        }

        bool InstallOne(std::size_t index, Function* descriptor, Event& row)
        {
            const auto& spec = specs[index];
            const auto offset = index % 6;
            const bool all = offset == 2 || offset == 5;
            row.declaringScript = spec.script;
            row.function = spec.function;
            if (!descriptor) {
                row.detail = "descriptor_unavailable_or_ambiguous";
                return false;
            }
            // Check the exact SDK template vtable before using its
            // metadata or reading the implementation-specific fields.
            const auto* bytes = reinterpret_cast<const unsigned char*>(descriptor);
            if (!Region(bytes, longSignatureOffset + 1, writable)) {
                row.detail = "descriptor_storage_unavailable";
                return false;
            }
            void** vtable{};
            std::memcpy(&vtable, bytes, sizeof(vtable));
            struct MetadataSlot { std::size_t index; std::uintptr_t rva; std::string_view prefix; };
            constexpr std::array metadataSlots{
                MetadataSlot{2, 0x1CE40, "488d4118c3cccccccccccccccccccccc"},
                MetadataSlot{4, 0x1CE60, "488b4128488902488bc2c3cccccccccc"},
                MetadataSlot{5, 0x1CE70, "0fb7413ac3cccccccccccccccccccccc"},
                MetadataSlot{6, 0x1CE80, "488b0551731100480570062501488905"},
                MetadataSlot{8, 0x6050, "b001c3cccccccccccccccccccccccccc"},
                MetadataSlot{9, 0x1CEA0, "0fb64140c3cccccccccccccccccccccc"},
            };
            if (vtable != Address(spec.vtable) ||
                !Region(vtable, (runSlot + 1) * sizeof(void*), readable, skseModule) ||
                !std::all_of(metadataSlots.begin(), metadataSlots.end(), [&](const auto& slot) {
                    return vtable[slot.index] == Address(slot.rva) &&
                        Prefix(Address(slot.rva), slot.prefix);
                }) ||
                vtable[hasStubSlot] != Address(hasStubRva) || vtable[runSlot] != Address(spec.run) ||
                !Prefix(Address(hasStubRva), "48837950000f95c0c3cccccccccccccc") ||
                !Prefix(Address(spec.run), all ? "48895c240848896c2410488974241857" :
                    "48895c240848896c2410488974241848")) {
                row.detail = "unexpected_or_modified_descriptor_vtable";
                return false;
            }
            row.native = descriptor->GetIsNative();
            row.isStatic = descriptor->GetIsStatic();
            row.parameterCount = descriptor->GetParamCount();
            row.returnType = static_cast<std::uint32_t>(descriptor->GetReturnType().GetUnmangledRawType());
            if (row.parameterCount == 1) {
                RE::BSFixedString parameterName;
                RE::BSScript::TypeInfo typeInfo;
                descriptor->GetParam(0, parameterName, typeInfo);
                row.parameterType = static_cast<std::uint32_t>(typeInfo.GetUnmangledRawType());
            }
            const auto expectedType = offset < 3 ? RE::BSScript::TypeInfo::RawType::kInt : RE::BSScript::TypeInfo::RawType::kString;
            if (descriptor->GetObjectTypeName() != RE::BSFixedString(spec.script) ||
                row.native != true || row.isStatic != false || row.parameterCount != (all ? 0u : 1u) ||
                row.returnType != 0 || (!all && row.parameterType != static_cast<std::uint32_t>(expectedType))) {
                row.detail = "metadata_mismatch";
                return false;
            }
            auto* slot = reinterpret_cast<void* volatile*>(const_cast<unsigned char*>(bytes) + callbackOffset);
            auto* original = Address(spec.callback);
            if (reinterpret_cast<std::uintptr_t>(slot) % alignof(void*) != 0 ||
                bytes[longSignatureOffset] != 0 || !Prefix(original, spec.prefix)) {
                row.detail = "native_callback_abi_mismatch";
                return false;
            }
            // On success the original is available before the replacement
            // becomes callable. A different callback is never overwritten.
            // Allocate the success evidence before modifying the slot.
            row.detail = "metadata_matches_expected; callback verified";
            originals[index].store(original, std::memory_order_release);
            const auto prior = InterlockedCompareExchangePointer(slot, replacements[index], original);
            if (prior != original && prior != replacements[index]) {
                row.detail = "native_callback_already_modified";
                return false;
            }
            return true;
        }

        bool Bootstrap(RE::BSScript::IVirtualMachine* vm)
        {
            std::lock_guard lock(inventoryMutex);
            Inventory result;
            try {
                if (!vm) {
                    inventory.detail = "Papyrus registration callback has no VM";
                    return true;
                }
                // Reserve every row and its fallback detail before
                // installing any hook. A later inventory exception must
                // not hide previously installed callbacks.
                result.detail = "Papyrus bootstrap inventory interrupted";
                result.descriptors.reserve(specs.size());
                for (std::size_t first = 0; first < specs.size(); first += 6) {
                    const auto functions = FindFunctions(*vm, first);
                    for (std::size_t i = 0; i < functions.size(); ++i) {
                        Event row{Kind::native_descriptor, Operation::descriptor};
                        if (InstallOne(first + i, functions[i].get(), row)) ++result.installed;
                        result.descriptors.push_back(std::move(row));
                    }
                }
                result.detail = "Bootstrap callback observation of attempted registration operations; mutation unverified";
                inventory = std::move(result);
            } catch (...) {
                inventory = std::move(result);
                SKSE::log::error("Passive SKSE bootstrap inventory failed");
            }
            SKSE::log::info("Passive SKSE bootstrap: {}/{} registration callbacks installed",
                inventory.installed, specs.size());
            InputQueryHooks::Install(vm, reinterpret_cast<std::uintptr_t>(skseModule));
            return true;
        }
    }

    void Initialize(const SKSE::LoadInterface& skse, bool optedIn) noexcept
    {
        try {
            std::lock_guard lock(inventoryMutex);
            if (!optedIn) return;
            if (skse.SKSEVersion() != 0x02000140 || !ExactModule()) {
                inventory.detail = "Unvalidated SKSE module or version";
                return;
            }
            verifiedModule.store(reinterpret_cast<std::uintptr_t>(skseModule), std::memory_order_release);
            const auto* raw = static_cast<const SKSE::detail::SKSEPapyrusInterface*>(
                skse.QueryInterface(SKSE::LoadInterface::kPapyrus));
            if (!Region(raw, sizeof(*raw), readable, skseModule) || raw->interfaceVersion != 1 ||
                !Region(reinterpret_cast<void*>(raw->Register), 1, executable, skseModule)) {
                inventory.detail = "SDK bootstrap registration interface failed validation";
                return;
            }
            // Registered descriptors can retain our function pointer for
            // the entire VM lifetime. Prevent unloading the containing
            // module even before the first passive report is requested.
            HMODULE self{};
            if (!GetModuleHandleExW(GET_MODULE_HANDLE_EX_FLAG_FROM_ADDRESS | GET_MODULE_HANDLE_EX_FLAG_PIN,
                reinterpret_cast<LPCWSTR>(&Bootstrap), &self)) {
                inventory.detail = "Observer module could not be pinned";
                return;
            }
            // Unlike CommonLib's convenience wrapper, the raw SDK
            // registration function queues this callback and cannot invoke
            // it immediately on a previously initialized VM.
            inventory.detail = raw->Register(reinterpret_cast<void*>(&Bootstrap)) ?
                "Waiting for SDK Papyrus registration bootstrap" : "SDK bootstrap registration failed";
        } catch (...) {
            SKSE::log::error("Passive bootstrap registration unavailable");
        }
    }

    Inventory Snapshot()
    {
        std::lock_guard lock(inventoryMutex);
        return inventory;
    }

    std::uintptr_t VerifiedModule() noexcept
    {
        return verifiedModule.load(std::memory_order_acquire);
    }
}
