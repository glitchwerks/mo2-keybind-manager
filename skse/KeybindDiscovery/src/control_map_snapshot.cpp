#include "control_map_snapshot.h"
#include "registration_hooks.h"

#include <RE/Skyrim.h>
#include <Windows.h>

namespace PassiveCapture::ControlMapSnapshot
{
    namespace {
        // Exact SKSE 2.0.20 GameInput.cpp InputManager::GetSingleton RVA,
        // confirmed by the addition at SKSE DLL RVA 0x536A.
        // Independently matches installed SE address library ID 514705.
        constexpr std::uintptr_t singletonRva = 0x02EC5BD0;

        bool ValidControlText(std::string_view name) noexcept
        {
            return !name.empty() && MultiByteToWideChar(CP_UTF8, MB_ERR_INVALID_CHARS, name.data(),
                static_cast<int>(name.size()), nullptr, 0) > 0;
        }
    }

    Capability Capture(Session& session)
    {
        // Called from the controlled, selected-load SKSE task only. The
        // task can execute on an engine thread distinct from the HWND owner.
        // Every foreign read uses bounded RPM, not a native dereference.
        if (!session.Loaded() || !RegistrationHooks::VerifiedModule() ||
            REL::Module::get().version() != REL::Version{1, 5, 97, 0}) {
            return {"control_map_raw", "unavailable", "Selected load or exact SE 1.5.97/SKSE 2.0.20 gate missing"};
        }

        const auto module = reinterpret_cast<std::uintptr_t>(GetModuleHandleW(nullptr));
        const REL::Relocation<std::uintptr_t> singleton{RE::Offset::ControlMap::Singleton};
        if (!module || singleton.address() != module + singletonRva) {
            return {"control_map_raw", "unavailable", "ControlMap singleton relocation does not match the exact SE RVA"};
        }

        // Bound synchronous engine-task work even on a modded map. RPM
        // refuses unreadable pages. ReadSnapshot requires two full matching
        // passes as well as local header/entry checks before publishing.
        const auto deadline = std::chrono::steady_clock::now() + std::chrono::milliseconds(50);
        const auto read = [&](std::uintptr_t address, void* destination, std::size_t bytes) noexcept {
            if (std::chrono::steady_clock::now() >= deadline) return false;
            SIZE_T copied{};
            return ReadProcessMemory(GetCurrentProcess(), reinterpret_cast<const void*>(address), destination, bytes, &copied) &&
                copied == bytes;
        };

        const auto available = session.Events().size() < maxEvents ? maxEvents - session.Events().size() : 0;
        auto snapshot = ReadSnapshot(read, singleton.address(), available);
        if (snapshot.rows.empty() && !snapshot.complete) {
            return {"control_map_raw", "unavailable", "ControlMap state unreadable, unstable or time budget exhausted"};
        }

        bool complete = snapshot.complete;
        for (const auto& row : snapshot.rows) {
            if (!row.control || !ValidControlText(*row.control) || !session.Publish(session.Generation(), row)) {
                complete = false;
            }
        }
        return {"control_map_raw", complete ? "observed" : "partial",
            "Matching raw SE device arrays across two bounded passes; per-device stability only, linked targets, enabled flags, context stack and gamepad type unverified"};
    }
}
