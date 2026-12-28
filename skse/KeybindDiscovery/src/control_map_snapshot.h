#pragma once

#include "passive_protocol.h"

#include <cstddef>
#include <limits>

namespace PassiveCapture::ControlMapSnapshot
{
    // These sizes match the exact Skyrim SE 1.5.97 InputManager, described
    // by the matching SKSE 2.0.20 GameInput.h and GameTypes.h. The newer
    // CommonLib ControlMap::UserEventMapping names the same 0x18-byte entry
    // fields. The matching SDK GetMappedKey disassembly at RVA 0x53B0
    // confirms the 17-context bound, 0x60 pointer array, 0x18/0x30 array
    // offsets and 0x18 mapping stride. The 1.5.97 scope is three devices.
    inline constexpr std::size_t contextCount = 17;
    inline constexpr std::size_t deviceCount = 3;
    inline constexpr std::size_t maxArrayRows = 512;
    inline constexpr std::size_t maxRows = 2048;
    inline constexpr std::size_t maxNameBytes = 256;

    struct Snapshot
    {
        std::vector<Event> rows;
        bool complete{};
    };

    namespace detail {
        struct ArrayHeader
        {
            std::uintptr_t entries{};
            std::uint32_t capacity{};
            std::uint32_t pad0C{};
            std::uint32_t count{};
            std::uint32_t pad14{};

            bool operator==(const ArrayHeader&) const = default;
        };

        struct UserEventMapping
        {
            std::uintptr_t name{};
            std::uint16_t inputKey{};
            std::uint16_t modifier{};
            std::int8_t indexInContext{};
            std::uint8_t remappable{};
            std::uint8_t linked{};
            std::uint8_t pad0F{};
            std::uint32_t groupFlags{};
            std::uint32_t pad14{};

            bool operator==(const UserEventMapping&) const = default;
        };

        static_assert(sizeof(ArrayHeader) == 0x18 && offsetof(ArrayHeader, count) == 0x10);
        static_assert(sizeof(UserEventMapping) == 0x18 &&
            offsetof(UserEventMapping, inputKey) == 0x08 &&
            offsetof(UserEventMapping, modifier) == 0x0A &&
            offsetof(UserEventMapping, indexInContext) == 0x0C &&
            offsetof(UserEventMapping, remappable) == 0x0D &&
            offsetof(UserEventMapping, linked) == 0x0E &&
            offsetof(UserEventMapping, groupFlags) == 0x10);

        template<class Reader>
        bool ReadBytes(const Reader& read, std::uintptr_t base, std::size_t offset, void* buffer, std::size_t size)
        {
            const auto available = std::numeric_limits<std::uintptr_t>::max() - base;
            return base && offset <= available && size <= available - offset &&
                read(base + offset, buffer, size);
        }

        template<class Reader, class T>
        bool ReadAt(const Reader& read, std::uintptr_t base, std::size_t offset, T& value)
        {
            return ReadBytes(read, base, offset, &value, sizeof(value));
        }

        template<class Reader>
        std::optional<std::string> CopyName(const Reader& read, std::uintptr_t pointer)
        {
            // Read small chunks in the common case, then use single bytes
            // near unreadable memory so a short valid string at a boundary
            // survives. Accept only a complete, nonempty string.
            std::string name;
            for (std::size_t offset = 0; offset <= maxNameBytes;) {
                std::array<char, 16> block{};
                auto count = std::min(block.size(), maxNameBytes + 1 - offset);
                if (!ReadBytes(read, pointer, offset, block.data(), count)) {
                    count = 1;
                    if (!ReadBytes(read, pointer, offset, block.data(), count)) return std::nullopt;
                }
                for (std::size_t index = 0; index < count; ++index) {
                    const auto byte = static_cast<unsigned char>(block[index]);
                    if (!byte) return name.empty() ? std::nullopt : std::optional{std::move(name)};
                    if (byte < 0x20 || byte == 0x7F || name.size() == maxNameBytes) return std::nullopt;
                    name.push_back(block[index]);
                }
                offset += count;
            }
            return std::nullopt;
        }

        struct DeviceObservation
        {
            ArrayHeader header;
            std::vector<UserEventMapping> entries;
            std::vector<Event> rows;
            bool complete{true};

            bool Matches(const DeviceObservation& other) const
            {
                const auto same = [](const Event& a, const Event& b) {
                    return a.control == b.control && a.context == b.context && a.device == b.device &&
                        a.rawKey == b.rawKey && a.rawModifier == b.rawModifier &&
                        a.indexInContext == b.indexInContext && a.remappable == b.remappable &&
                        a.linked == b.linked && a.groupFlags == b.groupFlags;
                };
                return header == other.header && entries == other.entries &&
                    std::equal(rows.begin(), rows.end(), other.rows.begin(), other.rows.end(), same);
            }
        };

        template<class Reader>
        std::optional<DeviceObservation> CopyDevice(const Reader& read, std::uintptr_t context,
            std::uint32_t contextIndex, std::uint32_t device, std::size_t limit)
        {
            const auto headerOffset = device * sizeof(ArrayHeader);
            DeviceObservation result;
            auto& before = result.header;
            if (!ReadAt(read, context, headerOffset, before) || before.count > before.capacity ||
                before.count > maxArrayRows || (before.count && !before.entries)) return std::nullopt;

            auto& entries = result.entries;
            entries.resize(before.count);
            if (!entries.empty() && !ReadBytes(read, before.entries, 0, entries.data(), entries.size() * sizeof(UserEventMapping))) {
                return std::nullopt;
            }

            for (const auto& mapping : entries) {
                if (result.rows.size() >= limit) {
                    result.complete = false;
                    break;
                }
                auto name = CopyName(read, mapping.name);
                if (!name || mapping.remappable > 1 || mapping.linked > 1) {
                    result.complete = false;
                    continue;
                }
                Event row{Kind::control_map, Operation::mapping};
                row.control = std::move(name);
                row.context = contextIndex;
                row.device = device;
                row.rawKey = mapping.inputKey;
                row.rawModifier = mapping.modifier;
                row.indexInContext = mapping.indexInContext;
                row.remappable = mapping.remappable != 0;
                row.linked = mapping.linked != 0;
                row.groupFlags = mapping.groupFlags;
                result.rows.push_back(std::move(row));
            }

            // Revalidate the header and the raw entries after copying names.
            // Keep an array only if its structure and data remained stable.
            ArrayHeader after{};
            std::vector<UserEventMapping> rechecked(before.count);
            if (!ReadAt(read, context, headerOffset, after) || after != before ||
                (!rechecked.empty() && !ReadBytes(read, after.entries, 0, rechecked.data(), rechecked.size() * sizeof(UserEventMapping))) ||
                entries != rechecked) return std::nullopt;

            return result;
        }

        struct MapPass
        {
            std::uintptr_t manager{};
            std::array<std::uintptr_t, contextCount> contexts{};
            std::array<std::array<std::optional<DeviceObservation>, deviceCount>, contextCount> devices{};
        };

        template<class Reader>
        std::optional<MapPass> ReadPass(const Reader& read, std::uintptr_t singleton, std::size_t limit)
        {
            constexpr auto contextsOffset = 0x60;
            MapPass pass;
            if (!ReadAt(read, singleton, 0, pass.manager) ||
                !ReadAt(read, pass.manager, contextsOffset, pass.contexts) || !pass.contexts[0]) return std::nullopt;

            std::size_t remaining = limit;
            for (std::uint32_t context = 0; context < contextCount; ++context) {
                if (!pass.contexts[context]) continue;
                for (std::uint32_t device = 0; device < deviceCount; ++device) {
                    auto& observation = pass.devices[context][device];
                    observation = CopyDevice(read, pass.contexts[context], context, device, remaining);
                    if (observation) remaining -= observation->rows.size();
                }
            }

            std::array<std::uintptr_t, contextCount> after{};
            std::uintptr_t current{};
            if (!ReadAt(read, singleton, 0, current) || pass.manager != current ||
                !ReadAt(read, current, contextsOffset, after) || pass.contexts != after) return std::nullopt;
            return pass;
        }
    }

    // Caller owns the selected-load, exact-runtime and stable-engine gate.
    // The reader must copy bytes safely without dereferencing foreign pointers.
    // Two complete passes catch changes between device copies without locks
    // or mutable engine operations. Matching sampled values are evidence of
    // stability, not a guarantee of an atomic snapshot.
    template<class Reader>
    Snapshot ReadSnapshot(const Reader& read, std::uintptr_t singleton, std::size_t limit)
    {
        limit = std::min(limit, maxRows);
        auto first = detail::ReadPass(read, singleton, limit);
        if (!first) return {};
        auto second = detail::ReadPass(read, singleton, limit);
        if (!second || first->manager != second->manager || first->contexts != second->contexts) return {};

        Snapshot result;
        result.complete = true;
        for (std::uint32_t context = 0; context < contextCount; ++context) {
            if (!first->contexts[context]) continue;
            for (std::uint32_t device = 0; device < deviceCount; ++device) {
                auto& before = first->devices[context][device];
                const auto& after = second->devices[context][device];
                if (!before || !after || !before->Matches(*after)) {
                    result.complete = false;
                    continue;
                }
                if (!before->complete || !after->complete) result.complete = false;
                for (auto& row : before->rows) result.rows.push_back(std::move(row));
            }
        }
        return result;
    }

    Capability Capture(Session& session);
}
