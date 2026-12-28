#pragma once

#include "passive_protocol.h"

namespace PassiveCapture::NativeListenerSnapshot
{
    // Call on the verified controlled-load SKSE task. The native lock only
    // permits an exact static image-resident dispatcher; no heap lock access.
    // Copies active input-listener ownership hints into the supplied report.
    Capability Capture(Session& session);
}
