#pragma once

#include <cmath>
#include <cstdint>
#include <iomanip>
#include <istream>
#include <limits>
#include <optional>
#include <ostream>
#include <string>
#include <string_view>
#include <vector>

namespace McmCapture
{
    struct Request
    {
        std::string id;
        std::string digest;
        std::string save;
    };

    struct Option
    {
        int index{};
        std::optional<std::string> state;
        std::string label;
        std::optional<int> key;
        int flags{};
    };

    struct Page
    {
        int index{};
        std::string name;
        std::string status = "skipped";
        std::optional<std::string> detail;
        std::vector<Option> options;
    };

    struct Menu
    {
        int registryIndex{};
        std::optional<int> registrationId;
        std::string name;
        std::string script;
        std::optional<std::string> plugin;
        std::optional<std::uint32_t> form;
        std::string status = "skipped";
        std::optional<std::string> detail;
        std::vector<Page> pages;
    };

    inline bool LowerHex(std::string_view value, std::size_t size)
    {
        return value.size() == size && value.find_first_not_of("0123456789abcdef") == value.npos;
    }

    // The digest identifies the requesting co-save. It is metadata supplied by
    // the offline caller; the DLL verifies the actual loaded save stem.
    inline std::optional<Request> ParseRequest(std::istream& input)
    {
        std::string header, extra;
        Request request;
        if (!std::getline(input, header) || header != "KBMMCM1" ||
            !std::getline(input, request.id) || !LowerHex(request.id, 32) ||
            !std::getline(input, request.digest) || !LowerHex(request.digest, 64) ||
            !std::getline(input, request.save) || request.save.empty() || request.save.size() > 512 ||
            request.save.find_first_of("/\\") != request.save.npos ||
            std::getline(input, extra) || !input.eof()) {
            return std::nullopt;
        }
        for (unsigned char c : request.save) {
            if (c < 0x20) {
                return std::nullopt;
            }
        }
        return request;
    }

    // CommonLibSSE NG 3.6.0 Array::empty() returns size() > 0. Use actual
    // lengths when deciding whether a VM array is populated.
    inline bool BoundedArrayLength(std::size_t length, std::size_t maximum)
    {
        return length != 0 && length <= maximum;
    }

    inline bool AlignedPageBuffers(std::size_t flags, std::size_t labels,
                                   std::size_t numbers, std::optional<std::size_t> states,
                                   std::size_t maximum)
    {
        return BoundedArrayLength(flags, maximum) && labels == flags &&
            numbers == flags && (!states || *states == flags);
    }

    inline bool IsAuthoritativeRoster(bool stockConsistent, std::size_t extras,
                                      bool replacementRoster, bool managerBusy)
    {
        return stockConsistent && extras == 0 && !replacementRoster && !managerBusy;
    }

    inline bool IsKeyMap(std::uint32_t packed)
    {
        return (packed & 0xFF) == 7;
    }

    inline int OptionFlags(std::uint32_t packed)
    {
        return static_cast<int>((packed >> 8) & 0xFF);
    }

    // SkyUI leaves the slot's original index intact when it skips "none" pages.
    inline bool IsPlaceholderPage(std::string_view name)
    {
        return name.size() == 4 &&
            (name[0] == 'n' || name[0] == 'N') &&
            (name[1] == 'o' || name[1] == 'O') &&
            (name[2] == 'n' || name[2] == 'N') &&
            (name[3] == 'e' || name[3] == 'E');
    }

    // A SkyUI keymap's integer code is stored in a Papyrus float array.
    inline std::optional<int> KeyCode(float value)
    {
        const double number = value;
        if (!std::isfinite(number) || std::trunc(number) != number ||
            number < std::numeric_limits<int>::min() || number > std::numeric_limits<int>::max()) {
            return std::nullopt;
        }
        return static_cast<int>(number);
    }

    // Preserve valid UTF-8 and escape any malformed source byte individually.
    inline std::size_t Utf8Length(std::string_view value, std::size_t index)
    {
        auto lead = static_cast<unsigned char>(value[index]);
        std::size_t length = lead >= 0xC2 && lead <= 0xDF ? 2 :
            lead >= 0xE0 && lead <= 0xEF ? 3 : lead >= 0xF0 && lead <= 0xF4 ? 4 : 0;
        if (!length || index + length > value.size()) {
            return 0;
        }
        for (std::size_t i = 1; i < length; ++i) {
            auto next = static_cast<unsigned char>(value[index + i]);
            if (next < 0x80 || next > 0xBF ||
                (i == 1 && ((lead == 0xE0 && next < 0xA0) ||
                            (lead == 0xED && next > 0x9F) ||
                            (lead == 0xF0 && next < 0x90) ||
                            (lead == 0xF4 && next > 0x8F)))) {
                return 0;
            }
        }
        return length;
    }

    inline void String(std::ostream& out, std::string_view value)
    {
        out << '"';
        for (std::size_t i = 0; i < value.size(); ++i) {
            auto c = static_cast<unsigned char>(value[i]);
            if (c == '"' || c == '\\') {
                out << '\\' << static_cast<char>(c);
            } else if (c >= 0x80 && Utf8Length(value, i)) {
                auto length = Utf8Length(value, i);
                out << value.substr(i, length);
                i += length - 1;
            } else if (c < 0x20 || c >= 0x80) {
                out << "\\u00" << std::hex << std::setw(2) << std::setfill('0')
                    << unsigned(c) << std::dec;
            } else {
                out << static_cast<char>(c);
            }
        }
        out << '"';
    }
    inline void NullableString(std::ostream& out, const std::optional<std::string>& value)
    {
        if (value) {
            String(out, *value);
        } else {
            out << "null";
        }
    }

    inline void Status(std::ostream& out, std::string_view status,
                       const std::optional<std::string>& detail)
    {
        out << ", \"status\": ";
        String(out, status);
        out << ", \"detail\": ";
        NullableString(out, detail);
    }

    inline void WriteJson(std::ostream& out, const Request& request, bool complete,
                          const std::optional<std::string>& error, const std::vector<Menu>& menus,
                          std::string_view rosterSource = "manager_arrays",
                          const std::optional<std::string>& rosterDetail = {})
    {
        out << "{\n  \"schema\": 1,\n  \"request_id\": ";
        String(out, request.id);
        out << ",\n  \"requested_cosave_sha256\": ";
        String(out, request.digest);
        out << ",\n  \"save_name\": ";
        String(out, request.save);
        out << ",\n  \"runtime_version\": \"1.5.97\",\n  \"complete\": "
            << (complete ? "true" : "false") << ",\n  \"error\": ";
        NullableString(out, error);
        out << ",\n  \"roster_source\": ";
        String(out, rosterSource);
        out << ",\n  \"roster_detail\": ";
        NullableString(out, rosterDetail);
        out << ",\n  \"menus\": [";
        bool firstMenu = true;
        for (const auto& menu : menus) {
            if (!firstMenu) {
                out << ',';
            }
            firstMenu = false;
            out << "\n    {\"registry_index\": " << menu.registryIndex << ", \"registration_id\": ";
            if (menu.registrationId) {
                out << *menu.registrationId;
            } else {
                out << "null";
            }
            out << ", \"menu_name\": ";
            String(out, menu.name);
            out << ", \"script\": ";
            String(out, menu.script);
            out << ", \"plugin\": ";
            NullableString(out, menu.plugin);
            out << ", \"form_id\": ";
            if (menu.form) {
                out << '"' << std::hex << std::setw(8) << std::setfill('0') << *menu.form << std::dec << '"';
            } else {
                out << "null";
            }
            Status(out, menu.status, menu.detail);
            out << ", \"pages\": [";
            bool firstPage = true;
            for (const auto& page : menu.pages) {
                if (!firstPage) {
                    out << ',';
                }
                firstPage = false;
                out << "{\"index\": " << page.index << ", \"name\": ";
                String(out, page.name);
                Status(out, page.status, page.detail);
                out << ", \"options\": [";
                bool firstOption = true;
                for (const auto& option : page.options) {
                    if (!firstOption) {
                        out << ',';
                    }
                    firstOption = false;
                    out << "{\"index\": " << option.index << ", \"state\": ";
                    NullableString(out, option.state);
                    out << ", \"label\": ";
                    String(out, option.label);
                    out << ", \"key_code\": ";
                    if (option.key) {
                        out << *option.key;
                    } else {
                        out << "null";
                    }
                    out << ", \"flags\": " << option.flags << '}';
                }
                out << "]}";
            }
            out << "]}";
        }
        out << "\n  ]\n}\n";
    }
}
