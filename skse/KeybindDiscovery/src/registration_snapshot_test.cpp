#include "registration_snapshot_reader.h"

#include <array>
#include <cstring>
#include <stdexcept>
#include <vector>

using namespace PassiveCapture::RegistrySnapshot;

void Check(bool ok, const char* message)
{
    if (!ok) throw std::runtime_error(message);
}

using Bytes = std::array<unsigned char, 0x38>;

template<class T>
void Write(Bytes& bytes, std::size_t offset, T value)
{
    std::memcpy(bytes.data() + offset, &value, sizeof(value));
}

std::uintptr_t Address(const Bytes& bytes)
{
    return reinterpret_cast<std::uintptr_t>(bytes.data());
}

void Link(Bytes& node, const Bytes& left, const Bytes& parent, const Bytes& right, bool nil = false)
{
    Write(node, 0x00, Address(left));
    Write(node, 0x08, Address(parent));
    Write(node, 0x10, Address(right));
    Write(node, 0x19, static_cast<unsigned char>(nil));
}

int main()
{
    Bytes holder{}, head{}, key{}, empty{}, setHead{}, setNode{}, emptyHead{};
    Write(holder, 0x08, Address(head));
    Write(holder, 0x10, std::uint64_t{2});
    Link(head, key, key, empty, true);
    Link(key, head, head, empty);
    Link(empty, head, key, head);
    Write(key, 0x20, std::uint32_t{42});
    Write(key, 0x28, Address(setHead));
    Write(key, 0x30, std::uint64_t{1});
    Link(setHead, setNode, setNode, setNode, true);
    Link(setNode, setHead, setHead, setHead);
    Write(setNode, 0x20, std::uint64_t{0x123456789abc});
    Write(empty, 0x20, std::uint32_t{43});
    Write(empty, 0x28, Address(emptyHead));
    Link(emptyHead, emptyHead, emptyHead, emptyHead, true);

    constexpr char control[] = "Jump\0Sprint";
    const std::vector<std::pair<std::uintptr_t, std::size_t>> regions{
        {Address(holder), holder.size()}, {Address(head), head.size()}, {Address(key), key.size()},
        {Address(empty), empty.size()}, {Address(setHead), setHead.size()}, {Address(setNode), setNode.size()},
        {Address(emptyHead), emptyHead.size()}, {reinterpret_cast<std::uintptr_t>(control), sizeof(control)},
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
    std::array<RawMembership, 2> rows{};
    auto copied = CopyMap(read, Address(holder), false, rows);
    Check(copied.complete && copied.count == 1 && rows[0].rawKey == 42 &&
          rows[0].handle == 0x123456789abc, "copy numeric registry and skip empty bucket");

    Write(key, 0x20, reinterpret_cast<std::uintptr_t>(control));
    Write(empty, 0x20, reinterpret_cast<std::uintptr_t>(control + 5));
    copied = CopyMap(read, Address(holder), true, rows);
    Check(copied.complete && copied.count == 1 && std::string_view(rows[0].control.data()) == "Jump",
          "copy named control without retaining native string pointer");

    copied = CopyMap(read, Address(holder), true, std::span<RawMembership>{});
    Check(!copied.complete && copied.count == 0, "bounded output capacity");
    Write(key, 0x20, std::uintptr_t{1});
    copied = CopyMap(read, Address(holder), true, rows);
    Check(!copied.complete && copied.count == 0, "unreadable control pointer fails closed");
    Write(key, 0x20, std::uint32_t{42});
    Write(empty, 0x20, std::uint32_t{42});
    copied = CopyMap(read, Address(holder), false, rows);
    Check(!copied.complete && copied.count == 0, "duplicate map keys reject the sample");
    Write(empty, 0x20, std::uint32_t{43});
    Link(empty, head, head, head);
    copied = CopyMap(read, Address(holder), false, rows);
    Check(!copied.complete && copied.count == 0, "mismatched child parent discards unverified map");
    Link(empty, head, key, key);
    copied = CopyMap(read, Address(holder), false, rows);
    Check(!copied.complete && copied.count == 0, "cyclic tree fails closed");
    Link(empty, head, key, head);
    Write(holder, 0x10, std::uint64_t{0xFFFFFFFFFFFFFFF0});
    copied = CopyMap(read, Address(holder), false, rows);
    Check(!copied.complete && copied.count == 0, "unreasonable map count rejected");
}
