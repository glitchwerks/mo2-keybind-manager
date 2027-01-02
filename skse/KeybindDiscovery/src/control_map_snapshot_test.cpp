#include "control_map_snapshot.h"

#include <array>
#include <cstdlib>
#include <cstring>
#include <iostream>
#include <vector>

using namespace PassiveCapture;
using namespace PassiveCapture::ControlMapSnapshot;

namespace {
    void Check(bool ok, const char* message)
    {
        if (!ok) {
            std::cerr << message << '\n';
            std::exit(EXIT_FAILURE);
        }
    }

    template<std::size_t Size, class T>
    void Write(std::array<unsigned char, Size>& bytes, std::size_t offset, T value)
    {
        std::memcpy(bytes.data() + offset, &value, sizeof(value));
    }

    template<class T>
    auto Address(const T& object)
    {
        return reinterpret_cast<std::uintptr_t>(&object);
    }

    struct Fixture
    {
        std::array<unsigned char, 0x128> manager{};
        std::array<unsigned char, 0x48> context{};
        std::array<unsigned char, 0x30> keyboard{};
        std::array<unsigned char, 0x18> mouse{};
        std::array<unsigned char, 0x18> gamepad{};
        std::uintptr_t singleton{Address(manager)};
        std::array<char, 9> activate{"Activate"};
        std::array<char, 5> jump{"Jump"};
        std::array<char, 7> attack{"Attack"};
        std::array<char, 5> menu{"Menu"};

        Fixture()
        {
            Write(manager, 0x60, Address(context));
            Write(context, 0x00, Address(keyboard));
            Write(context, 0x08, std::uint32_t{2});
            Write(context, 0x10, std::uint32_t{2});
            Write(context, 0x18, Address(mouse));
            Write(context, 0x20, std::uint32_t{1});
            Write(context, 0x28, std::uint32_t{1});
            Write(context, 0x30, Address(gamepad));
            Write(context, 0x38, std::uint32_t{1});
            Write(context, 0x40, std::uint32_t{1});
            Write(keyboard, 0x00, Address(activate));
            Write(keyboard, 0x08, std::uint16_t{18});
            Write(keyboard, 0x0A, std::uint16_t{0xFFFF});
            Write(keyboard, 0x0C, std::int8_t{-1});
            Write(keyboard, 0x0D, std::uint8_t{1});
            Write(keyboard, 0x10, std::uint32_t{0x12345678});
            Write(keyboard, 0x18, Address(jump));
            Write(keyboard, 0x20, std::uint16_t{0xFF});
            Write(mouse, 0x00, Address(attack));
            Write(mouse, 0x08, std::uint16_t{0});
            Write(mouse, 0x0A, std::uint16_t{8});
            Write(mouse, 0x0E, std::uint8_t{1});
            Write(gamepad, 0x00, Address(menu));
            Write(gamepad, 0x08, std::uint16_t{0x1000});
        }

        bool Read(std::uintptr_t address, void* destination, std::size_t size) const
        {
            const std::pair<std::uintptr_t, std::size_t> regions[]{
                {Address(manager), manager.size()}, {Address(context), context.size()},
                {Address(keyboard), keyboard.size()}, {Address(mouse), mouse.size()},
                {Address(gamepad), gamepad.size()}, {Address(singleton), sizeof(singleton)},
                {Address(activate), activate.size()}, {Address(jump), jump.size()},
                {Address(attack), attack.size()}, {Address(menu), menu.size()},
            };
            for (const auto& [start, length] : regions) {
                if (address >= start && address - start <= length && size <= length - (address - start)) {
                    std::memcpy(destination, reinterpret_cast<const void*>(address), size);
                    return true;
                }
            }
            return false;
        }
    };
}

int main()
{
    Fixture fixture;
    auto read = [&](std::uintptr_t address, void* destination, std::size_t size) {
        return fixture.Read(address, destination, size);
    };
    const auto slot = Address(fixture.singleton);
    auto sample = ReadSnapshot(read, slot, 32);
    Check(sample.complete && sample.rows.size() == 4, "capture three device maps and unbound entries");
    auto& row = sample.rows[0];
    Check(row.kind == Kind::control_map && row.operation == Operation::mapping &&
        row.context == 0 && row.device == 0 && row.control == "Activate" &&
        row.rawKey == 18 && row.rawModifier == 0xFFFF && row.indexInContext == -1 &&
        row.remappable == true && row.linked == false && row.groupFlags == 0x12345678,
        "capture exact raw field layout");
    Check(sample.rows[1].rawKey == 0xFF && sample.rows[1].control == "Jump",
        "preserve explicit unbound sentinel");
    Check(sample.rows[2].device == 1 && sample.rows[2].rawKey == 0 &&
        sample.rows[2].rawModifier == 8 && sample.rows[2].linked == true, "mouse row and linked flag");
    Check(sample.rows[3].device == 2 && sample.rows[3].rawKey == 0x1000,
        "preserve gamepad mask without inferring a normalized key");

    sample = ReadSnapshot(read, slot, 2);
    Check(!sample.complete && sample.rows.size() == 2, "bounded output keeps validated rows and reports partial");

    Write(fixture.context, 0x10, std::uint32_t{3});
    sample = ReadSnapshot(read, slot, 32);
    Check(!sample.complete && sample.rows.size() == 2, "count beyond array capacity rejects the invalid array");
    Write(fixture.context, 0x10, std::uint32_t{2});

    Write(fixture.keyboard, 0x00, std::uintptr_t{1});
    sample = ReadSnapshot(read, slot, 32);
    Check(!sample.complete && sample.rows.size() == 3, "unreadable name never poisons other valid rows");
    Write(fixture.keyboard, 0x00, Address(fixture.activate));

    Write(fixture.keyboard, 0x0D, std::uint8_t{2});
    sample = ReadSnapshot(read, slot, 32);
    Check(!sample.complete && sample.rows.size() == 3, "invalid raw boolean is skipped");
    Write(fixture.keyboard, 0x0D, std::uint8_t{1});

    std::size_t readsOfKeyboard{};
    auto unstable = [&](std::uintptr_t address, void* destination, std::size_t size) {
        if (address == Address(fixture.keyboard) && ++readsOfKeyboard == 2) {
            Write(fixture.keyboard, 0x08, std::uint16_t{19});
        }
        return fixture.Read(address, destination, size);
    };
    sample = ReadSnapshot(unstable, slot, 32);
    Check(!sample.complete && sample.rows.size() == 2, "concurrent entry changes discard an entire unstable array");

    // A device can change after its local header/entry double-check and
    // before another device is captured. A full second pass must reject
    // that otherwise coherent but stale device rather than claim observed.
    Write(fixture.keyboard, 0x08, std::uint16_t{18});
    bool changedBetweenDevices{};
    auto crossDeviceChange = [&](std::uintptr_t address, void* destination, std::size_t size) {
        if (address == Address(fixture.mouse) && !changedBetweenDevices) {
            changedBetweenDevices = true;
            Write(fixture.keyboard, 0x08, std::uint16_t{19});
        }
        return fixture.Read(address, destination, size);
    };
    sample = ReadSnapshot(crossDeviceChange, slot, 32);
    Check(!sample.complete && sample.rows.size() == 2,
        "full second pass discards a device changed after local validation");

    // A cached name can change without changing the pointer in the entry.
    bool changedText{};
    auto crossDeviceNameChange = [&](std::uintptr_t address, void* destination, std::size_t size) {
        if (address == Address(fixture.mouse) && !changedText) {
            changedText = true;
            fixture.activate[0] = 'a';
        }
        return fixture.Read(address, destination, size);
    };
    sample = ReadSnapshot(crossDeviceNameChange, slot, 32);
    Check(!sample.complete && sample.rows.size() == 2,
        "full second pass validates owned text as well as native pointers");

    fixture.singleton = 0;
    sample = ReadSnapshot(read, slot, 32);
    Check(!sample.complete && sample.rows.empty(), "null singleton yields no evidence");
}
