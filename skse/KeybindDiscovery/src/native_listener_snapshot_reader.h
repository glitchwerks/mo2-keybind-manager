#pragma once

#include <algorithm>
#include <array>
#include <cstddef>
#include <cstdint>
#include <limits>
#include <span>

namespace PassiveCapture::NativeListenerSnapshot
{
    inline constexpr std::size_t maxListeners = 256;

    struct RawListener
    {
        std::uint32_t index{};
        std::uintptr_t vtable{};
        std::uintptr_t handler{};
    };

    struct CopyResult
    {
        std::size_t count{};
        bool valid{};
        bool complete{};
        bool deferred{};
    };

    inline bool IsImageResident(std::uintptr_t image, std::uintptr_t allocationBase, bool imageRegion) noexcept
    {
        return imageRegion && image && allocationBase == image;
    }

    namespace detail
    {
        // SKSE 2.0.20 GameTypes.h tArray and GameEvents.h EventDispatcher.
        struct ArrayHeader
        {
            std::uintptr_t data;
            std::uint32_t capacity;
            std::uint32_t pad0C;
            std::uint32_t count;
            std::uint32_t pad14;
        };
        static_assert(sizeof(ArrayHeader) == 0x18 && offsetof(ArrayHeader, count) == 0x10);

        template<class Reader, class T>
        bool ReadAt(const Reader& read, std::uintptr_t base, std::size_t offset, T& value)
        {
            return base && offset <= std::numeric_limits<std::uintptr_t>::max() - base &&
                read(base + offset, &value, sizeof(value));
        }

        inline bool ValidArray(const ArrayHeader& header)
        {
            return header.count <= header.capacity && (!header.count || header.data);
        }
    }

    // The caller holds the input dispatcher native lock. Read scalar pointers
    // into owned storage and never call a listener or retain its object.
    template<class Reader>
    CopyResult CopyListeners(const Reader& read, std::uintptr_t source, std::span<RawListener> output)
    {
        using namespace detail;
        ArrayHeader active{}, pendingAdds{}, pendingRemoves{};
        std::uint8_t notifying{};
        if (!ReadAt(read, source, 0x00, active) || !ReadAt(read, source, 0x18, pendingAdds) ||
            !ReadAt(read, source, 0x30, pendingRemoves) || !ReadAt(read, source, 0x50, notifying) ||
            !ValidArray(active) || !ValidArray(pendingAdds) || !ValidArray(pendingRemoves) || notifying > 1) {
            return {};
        }

        const bool deferred = notifying || pendingAdds.count || pendingRemoves.count;
        const auto count = std::min({static_cast<std::size_t>(active.count), maxListeners, output.size()});
        std::array<std::uintptr_t, maxListeners> sinks{};
        if (count && !read(active.data, sinks.data(), count * sizeof(sinks[0]))) return {};

        bool complete = !deferred && count == active.count;
        for (std::size_t i = 0; i < count; ++i) {
            const auto sink = sinks[i];
            if (sink && std::find(sinks.begin(), sinks.begin() + i, sink) != sinks.begin() + i) return {};
            RawListener row{static_cast<std::uint32_t>(i)};
            // Slot 0 is the virtual destructor; slot 1 is ReceiveEvent /
            // ProcessEvent. Copy it to validate that the table is readable.
            if (!ReadAt(read, sink, 0, row.vtable) ||
                !ReadAt(read, row.vtable, sizeof(std::uintptr_t), row.handler) || !row.handler) {
                row.vtable = row.handler = 0;
                complete = false;
            }
            output[i] = row;
        }
        return {count, true, complete, deferred};
    }
}
