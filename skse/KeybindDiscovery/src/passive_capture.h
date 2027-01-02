#pragma once

#include "passive_protocol.h"
#include <SKSE/SKSE.h>

namespace PassiveCapture
{
    void Initialize(const SKSE::LoadInterface& skse) noexcept;

    // Only scalar/copy-owned observations cross this boundary. The
    // wrapper obtains a token before, and publishes after, its original call.
    std::optional<Invocation> BeginInvocation() noexcept;
    void PublishInvocation(const Invocation& invocation, Event event) noexcept;
    void DropInvocation(const Invocation& invocation) noexcept;

    // A request-file opt-in (even malformed) suppresses lab dispatch for
    // the load. Always deliver lifecycle messages to McmCapture with this flag.
    bool OnMessage(SKSE::MessagingInterface::Message* message) noexcept;
}
