#pragma once

#include "passive_protocol.h"

namespace PassiveCapture::RegistrySnapshot
{
    // Copies only static SKSE table membership into the owned report copy.
    // The VM and engine control map are deliberately outside this boundary.
    Capability Capture(Session& session, std::optional<std::uint64_t> ageMilliseconds);
}
