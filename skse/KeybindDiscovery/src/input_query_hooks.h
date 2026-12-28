#pragma once

#include "passive_protocol.h"

namespace RE::BSScript { class IVirtualMachine; }

namespace PassiveCapture::InputQueryHooks
{
    // Called only during the exact SKSE registration bootstrap, after its
    // binary identity has been verified and the companion pinned.
    void Install(RE::BSScript::IVirtualMachine* vm, std::uintptr_t verifiedModule) noexcept;
    void BeginLoad(std::uint64_t generation) noexcept;
    Capability Snapshot(std::size_t reportRows);
}
