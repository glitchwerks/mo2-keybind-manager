#pragma once

#include <array>
#include <cstdint>

namespace PassiveCapture
{
    struct EngineTaskIdentity
    {
        std::uintptr_t main{};
        std::uintptr_t window{};
        std::uint32_t thread{};
        std::array<std::uint8_t, 8> flags{};

        bool MatchesGameWindow(std::uint32_t currentThread, std::uint32_t windowThread,
            std::uint32_t currentProcess, std::uint32_t windowProcess) const noexcept
        {
            for (auto flag : flags) if (flag > 1) return false;
            return main && window && currentThread && thread && thread == windowThread &&
                currentProcess && currentProcess == windowProcess &&
                !flags[0] && !flags[1] && !flags[2] && !flags[5];
        }

        bool SameIdentity(const EngineTaskIdentity& other) const noexcept
        {
            return main == other.main && window == other.window && thread == other.thread;
        }
    };
}
