#pragma once

#include "passive_protocol.h"

#include <SKSE/SKSE.h>

namespace PassiveCapture::RegistrationHooks
{
    struct Inventory
    {
        std::vector<Event> descriptors;
        std::size_t installed{};
        std::string detail{"Passive request was not present at bootstrap"};
    };

    void Initialize(const SKSE::LoadInterface& skse, bool optedIn) noexcept;
    Inventory Snapshot();
    // Exact release module base, available only after the version/file hash
    // gate. The static registries remain resident for the process lifetime.
    std::uintptr_t VerifiedModule() noexcept;
}
