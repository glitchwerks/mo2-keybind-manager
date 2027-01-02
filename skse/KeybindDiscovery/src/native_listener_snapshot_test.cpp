#include "native_listener_snapshot_reader.h"

#include <array>
#include <cstdlib>
#include <cstring>
#include <iostream>
#include <utility>

using namespace PassiveCapture::NativeListenerSnapshot;

void Check(bool ok, const char* message)
{
    if (!ok) {
        std::cerr << message << '\n';
        std::exit(1);
    }
}

template<std::size_t N, class T>
void Write(std::array<unsigned char, N>& bytes, std::size_t offset, T value)
{
    std::memcpy(bytes.data() + offset, &value, sizeof(value));
}

template<std::size_t N>
std::uintptr_t Address(const std::array<unsigned char, N>& bytes)
{
    return reinterpret_cast<std::uintptr_t>(bytes.data());
}

int main()
{
    Check(IsImageResident(0x1000, 0x1000, true) && !IsImageResident(0x1000, 0x2000, true) &&
        !IsImageResident(0x1000, 0x1000, false) && !IsImageResident(0, 0, true),
        "only a static dispatcher in the exact executable image permits native lock acquisition");

    std::array<unsigned char, 0x58> source{};
    std::array<unsigned char, 0x10> sinks{}, vtable{};
    std::array<unsigned char, 0x8> first{}, second{};
    Write(source, 0x00, Address(sinks));
    Write(source, 0x08, std::uint32_t{2});
    Write(source, 0x10, std::uint32_t{2});
    Write(sinks, 0x00, Address(first));
    Write(sinks, 0x08, Address(second));
    Write(first, 0x00, Address(vtable));
    Write(second, 0x00, Address(vtable));
    Write(vtable, 0x08, std::uintptr_t{0x1234});

    const std::array regions{
        std::pair{Address(source), source.size()}, std::pair{Address(sinks), sinks.size()},
        std::pair{Address(vtable), vtable.size()}, std::pair{Address(first), first.size()},
        std::pair{Address(second), second.size()}
    };
    const auto read = [&](std::uintptr_t address, void* destination, std::size_t size) {
        for (const auto& [start, bytes] : regions) {
            if (address >= start && address - start <= bytes && size <= bytes - (address - start)) {
                std::memcpy(destination, reinterpret_cast<const void*>(address), size);
                return true;
            }
        }
        return false;
    };

    std::array<RawListener, 2> rows{};
    auto result = CopyListeners(read, Address(source), rows);
    Check(result.valid && result.complete && result.count == 2 && rows[0].index == 0 &&
        rows[1].index == 1 && rows[0].vtable == Address(vtable) && rows[1].handler == 0x1234,
        "copy two registered listeners sharing a vtable without invoking handlers");

    result = CopyListeners(read, Address(source), std::span<RawListener>{rows.data(), 1});
    Check(result.valid && !result.complete && result.count == 1, "respect bounded output capacity");

    Write(first, 0x00, std::uintptr_t{1});
    result = CopyListeners(read, Address(source), rows);
    Check(result.valid && !result.complete && result.count == 2 && rows[0].vtable == 0 &&
        rows[1].handler == 0x1234, "retain unresolved listener and intact neighboring listener");
    Write(first, 0x00, Address(vtable));

    Write(sinks, 0x08, Address(first));
    result = CopyListeners(read, Address(source), rows);
    Check(!result.valid && result.count == 0, "duplicate registered sink rejects sample");
    Write(sinks, 0x08, Address(second));

    Write(source, 0x10, std::uint32_t{3});
    result = CopyListeners(read, Address(source), rows);
    Check(!result.valid && result.count == 0, "count greater than capacity rejects sample");
    Write(source, 0x10, std::uint32_t{2});

    Write(source, 0x00, std::uintptr_t{1});
    result = CopyListeners(read, Address(source), rows);
    Check(!result.valid && result.count == 0, "unreadable active sink array rejects sample");
    Write(source, 0x00, Address(sinks));

    Write(source, 0x18, Address(sinks));
    Write(source, 0x20, std::uint32_t{2});
    Write(source, 0x28, std::uint32_t{1});
    result = CopyListeners(read, Address(source), rows);
    Check(result.valid && !result.complete && result.deferred && result.count == 2,
        "deferred add indicates partial active-list evidence");
    Write(source, 0x28, std::uint32_t{0});

    Write(source, 0x50, std::uint8_t{2});
    result = CopyListeners(read, Address(source), rows);
    Check(!result.valid && result.count == 0, "invalid notification flag rejects sample");
    Write(source, 0x50, std::uint8_t{0});

    Write(source, 0x00, std::uintptr_t{0});
    Write(source, 0x08, std::uint32_t{0});
    Write(source, 0x10, std::uint32_t{0});
    result = CopyListeners(read, Address(source), rows);
    Check(result.valid && result.complete && result.count == 0, "empty active list is a complete snapshot");
}
