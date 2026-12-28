#include "native_listener_snapshot.h"
#include "native_listener_snapshot_reader.h"
#include "registration_hooks.h"

#include <RE/Skyrim.h>
#include <Windows.h>
#include <intrin.h>

#include <chrono>
#include <string_view>

namespace PassiveCapture::NativeListenerSnapshot
{
    namespace {
        // SKSE 2.0.20 GameInput.cpp: InputEventDispatcher::GetSingleton.
        // NAC Address Library 1.5.97 ID 516574 independently maps to this RVA.
        constexpr std::uintptr_t dispatcherRva = 0x02F257A8;
        constexpr std::size_t lockOffset = 0x48;
        constexpr std::size_t dispatcherBytes = 0x58;
        using EventSource = RE::BSTEventSource<RE::InputEvent*>;
        static_assert(sizeof(EventSource) == dispatcherBytes && offsetof(EventSource, lock) == lockOffset);
        static_assert(offsetof(EventSource, sinks) == 0 && offsetof(EventSource, pendingRegisters) == 0x18 &&
            offsetof(EventSource, pendingUnregisters) == 0x30 && offsetof(EventSource, notifying) == 0x50);

        // RE::BSSpinLock and SKSE SimpleLock have thread ID then lock count.
        // Mirror the uncontended branch of CommonLib's BSAtomic.cpp using a
        // nonblocking acquire, so we never wait for an input callback.
        struct NativeLock
        {
            volatile LONG owner;
            volatile LONG count;
        };
        static_assert(sizeof(NativeLock) == sizeof(RE::BSSpinLock));

        class TryLock
        {
        public:
            explicit TryLock(NativeLock& lock) noexcept : lock_(lock)
            {
                if (InterlockedCompareExchange(&lock_.count, 1, 0) != 0) return;
                if (lock_.owner != 0) {
                    InterlockedCompareExchange(&lock_.count, 0, 1);
                    return;
                }
                lock_.owner = static_cast<LONG>(GetCurrentThreadId());
                _mm_sfence();
                acquired_ = true;
            }

            ~TryLock()
            {
                if (!acquired_) return;
                lock_.owner = 0;
                _mm_mfence();
                InterlockedCompareExchange(&lock_.count, 0, 1);
            }

            TryLock(const TryLock&) = delete;
            TryLock& operator=(const TryLock&) = delete;
            bool Acquired() const noexcept { return acquired_; }

        private:
            NativeLock& lock_;
            bool acquired_{};
        };

        constexpr DWORD readable = PAGE_READONLY | PAGE_READWRITE | PAGE_WRITECOPY |
            PAGE_EXECUTE_READ | PAGE_EXECUTE_READWRITE | PAGE_EXECUTE_WRITECOPY;
        constexpr DWORD executable = PAGE_EXECUTE | PAGE_EXECUTE_READ | PAGE_EXECUTE_READWRITE | PAGE_EXECUTE_WRITECOPY;

        bool Region(std::uintptr_t address, std::size_t bytes, DWORD protection,
                    MEMORY_BASIC_INFORMATION& info) noexcept
        {
            if (!address || !bytes || !VirtualQuery(reinterpret_cast<const void*>(address), &info, sizeof(info)) ||
                info.State != MEM_COMMIT || (info.Protect & (PAGE_GUARD | PAGE_NOACCESS)) ||
                !(info.Protect & protection)) return false;
            const auto start = reinterpret_cast<std::uintptr_t>(info.BaseAddress);
            return address >= start && address - start <= info.RegionSize && bytes <= info.RegionSize - (address - start);
        }

        std::uintptr_t ImageOwner(std::uintptr_t address, std::size_t size) noexcept
        {
            MEMORY_BASIC_INFORMATION info{};
            if (!Region(address, size, readable, info) || info.Type != MEM_IMAGE) return 0;
            return reinterpret_cast<std::uintptr_t>(info.AllocationBase);
        }

        bool ReadMemory(std::uintptr_t address, void* destination, std::size_t bytes) noexcept
        {
            SIZE_T copied{};
            return ReadProcessMemory(GetCurrentProcess(), reinterpret_cast<const void*>(address), destination,
                bytes, &copied) && copied == bytes;
        }

        struct DispatcherContext
        {
            std::uintptr_t address{};
            std::uintptr_t singletonSlot{};
        };

        DispatcherContext Dispatcher() noexcept
        {
            const auto module = reinterpret_cast<std::uintptr_t>(GetModuleHandleW(nullptr));
            if (!module || !RegistrationHooks::VerifiedModule()) return {};
            if (REL::Module::get().version() != REL::Version{1, 5, 97, 0}) return {};
            const REL::Relocation<std::uintptr_t> address{RE::Offset::BSInputDeviceManager::Singleton};
            if (address.address() != module + dispatcherRva ||
                ImageOwner(address.address(), sizeof(std::uintptr_t)) != module) return {};

            std::uintptr_t dispatcher{};
            MEMORY_BASIC_INFORMATION info{};
            if (!ReadMemory(address.address(), &dispatcher, sizeof(dispatcher)) || dispatcher % alignof(std::uintptr_t) ||
                !Region(dispatcher, dispatcherBytes, PAGE_READWRITE | PAGE_WRITECOPY, info) ||
                !IsImageResident(module, reinterpret_cast<std::uintptr_t>(info.AllocationBase), info.Type == MEM_IMAGE)) {
                return {};
            }
            // The input device manager uses BSTSingletonSDM's static buffer.
            // NAC's exact 1.5.97 runtime corroborates that the dispatcher is
            // directly in the executable image. Never acquire a lock on a
            // potentially freed heap object when SKSE runs the task off-main.
            return {dispatcher, address.address()};
        }

        struct OwnerHint
        {
            std::uintptr_t image{};
            bool validHandler{};
        };

        OwnerHint Inspect(const RawListener& listener) noexcept
        {
            MEMORY_BASIC_INFORMATION code{};
            if (!listener.vtable || !Region(listener.handler, 1, executable, code)) return {};
            return {ImageOwner(listener.vtable, 2 * sizeof(std::uintptr_t)), true};
        }

        std::optional<std::string> ModuleBasename(const RawListener& listener, const OwnerHint& hint)
        {
            // The lock has been released. Recheck the image identity using
            // numeric addresses before asking Windows for its basename.
            if (!hint.image || ImageOwner(listener.vtable, 2 * sizeof(std::uintptr_t)) != hint.image) {
                return std::nullopt;
            }
            std::array<wchar_t, 1024> path{};
            const auto size = GetModuleFileNameW(reinterpret_cast<HMODULE>(hint.image), path.data(),
                static_cast<DWORD>(path.size()));
            if (!size || size >= path.size()) return std::nullopt;
            std::wstring_view name{path.data(), size};
            if (const auto slash = name.find_last_of(L"/\\"); slash != name.npos) name.remove_prefix(slash + 1);
            if (name.empty() || name.size() > 255 || name.find(L':') != name.npos || name == L"." || name == L"..") {
                return std::nullopt;
            }
            const auto count = WideCharToMultiByte(CP_UTF8, WC_ERR_INVALID_CHARS, name.data(),
                static_cast<int>(name.size()), nullptr, 0, nullptr, nullptr);
            if (count <= 0 || count > 255) return std::nullopt;
            std::string result(static_cast<std::size_t>(count), '\0');
            if (WideCharToMultiByte(CP_UTF8, WC_ERR_INVALID_CHARS, name.data(), static_cast<int>(name.size()),
                    result.data(), count, nullptr, nullptr) != count ||
                std::any_of(result.begin(), result.end(), [](unsigned char value) { return value < 0x20 || value == 0x7F; })) {
                return std::nullopt;
            }
            return result;
        }
    }

    Capability Capture(Session& session)
    {
        constexpr auto capability = "native_listener_snapshot";
        if (!session.Loaded()) return {capability, "unavailable", "Selected save load failed"};
        const auto dispatcher = Dispatcher();
        if (!dispatcher.address) return {capability, "unavailable", "Input dispatcher singleton, static image residence or exact runtime ABI unavailable"};

        std::array<RawListener, maxListeners> listeners{};
        std::array<OwnerHint, maxListeners> owners{};
        const auto limit = (std::min)(maxListeners, maxEvents - session.Events().size());
        CopyResult result;
        bool timedOut = false;
        bool consistent = false;
        {
            TryLock lock(*reinterpret_cast<NativeLock*>(dispatcher.address + lockOffset));
            if (!lock.Acquired()) return {capability, "unavailable", "Input dispatcher lock busy"};
            const auto deadline = std::chrono::steady_clock::now() + std::chrono::milliseconds(25);
            const auto expired = [&]() {
                timedOut = std::chrono::steady_clock::now() >= deadline;
                return timedOut;
            };
            const auto read = [&](std::uintptr_t address, void* destination, std::size_t bytes) {
                return !expired() && ReadMemory(address, destination, bytes);
            };
            std::uintptr_t current{};
            consistent = read(dispatcher.singletonSlot, &current, sizeof(current)) && current == dispatcher.address;
            if (consistent) {
                result = CopyListeners(read, dispatcher.address, std::span<RawListener>{listeners.data(), limit});
                for (std::size_t i = 0; i < result.count && !expired(); ++i) owners[i] = Inspect(listeners[i]);
                consistent = read(dispatcher.singletonSlot, &current, sizeof(current)) && current == dispatcher.address;
            }
        }
        if (timedOut) return {capability, "unavailable", "Input dispatcher read exceeded time budget"};
        if (!consistent) return {capability, "unavailable", "Input dispatcher singleton changed during snapshot"};
        if (!result.valid) return {capability, "unavailable", "Input dispatcher list failed layout validation"};

        bool complete = result.complete;
        for (std::size_t i = 0; i < result.count; ++i) {
            Event event{Kind::native_listener, Operation::listener};
            event.listenerIndex = listeners[i].index;
            event.nativeModule = ModuleBasename(listeners[i], owners[i]);
            if (event.nativeModule) {
                event.detail = "vtable image owner; input filter unknown";
            } else {
                complete = false;
                event.detail = owners[i].validHandler ? "listener vtable image has no attributable module; owner unknown" :
                    "listener vtable or handler unreadable; owner unknown";
            }
            if (!session.Publish(session.Generation(), event)) complete = false;
        }
        return {capability, complete ? "observed" : "partial", result.deferred ?
            "Active sink list copied with deferred changes; vtable image provides module ownership hints only" :
            "Bounded active sink list copied under static image-resident native lock; vtable image provides module ownership hints only"};
    }
}
