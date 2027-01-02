#pragma once

#include <SKSE/SKSE.h>

namespace McmCapture
{
    void OnMessage(SKSE::MessagingInterface::Message* message, bool suppressRequests = false);
}
