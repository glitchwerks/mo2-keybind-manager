#pragma once

#include <cstdint>
#include <SKSE/SKSE.h>

namespace PassiveCapture
{
    void Initialize(std::uint32_t skseVersion) noexcept;

    // A request-file opt-in (even malformed) suppresses lab dispatch for
    // the load. Always deliver lifecycle messages to McmCapture with this flag.
    bool OnMessage(SKSE::MessagingInterface::Message* message) noexcept;
}
