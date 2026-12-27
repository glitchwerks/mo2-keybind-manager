#include "mcm_protocol.h"

#include <iostream>
#include <limits>
#include <sstream>
#include <stdexcept>

using namespace McmCapture;

void Check(bool result, const char* description)
{
    if (!result) {
        throw std::runtime_error(description);
    }
}

int main()
{
    const auto requestText = "KBMMCM1\n" + std::string(32, 'a') + "\n" +
                             std::string(64, 'b') + "\nSave123\n";
    std::istringstream input(requestText);
    auto request = ParseRequest(input);
    Check(request && request->save == "Save123", "valid request");
    std::istringstream extra(requestText + "extra\n");
    Check(!ParseRequest(extra), "reject trailing data");
    std::istringstream invalid("KBMMCM1\n" + std::string(32, 'A') + "\n" +
                              std::string(64, 'b') + "\nSave123\n");
    Check(!ParseRequest(invalid), "reject noncanonical request id");
    Check(IsKeyMap(0x407) && !IsKeyMap(0x406), "recognize flagged keymap");
    Check(OptionFlags(0xAB0407) == 4, "decode only flags byte");
    Check(KeyCode(-1.0f) == -1 && KeyCode(0.0f) == 0 && KeyCode(65535.0f) == 65535,
          "preserve numeric values and sentinels");
    Check(!KeyCode(1.5f) && !KeyCode(std::numeric_limits<float>::infinity()) &&
              !KeyCode(2147483648.0f),
          "reject invalid Papyrus float values");

    Check(IsPlaceholderPage("none") && IsPlaceholderPage("NoNe") &&
          !IsPlaceholderPage("") && !IsPlaceholderPage("none other"),
          "recognize unused named-page slots like SkyUI");
    Check(BoundedArrayLength(128, 4096), "populated Papyrus array");
    Check(!BoundedArrayLength(0, 4096) && !BoundedArrayLength(4097, 4096),
          "reject empty and oversized Papyrus arrays");
    Check(AlignedPageBuffers(128, 128, 128, 128, 4096), "aligned SkyUI buffers");
    Check(AlignedPageBuffers(128, 128, 128, std::nullopt, 4096), "optional state map");
    Check(!AlignedPageBuffers(128, 127, 128, 128, 4096) &&
          !AlignedPageBuffers(128, 128, 128, 1, 4096) &&
          !AlignedPageBuffers(0, 0, 0, 0, 4096), "reject misaligned or empty buffers");
    Check(IsAuthoritativeRoster(true, 0, false, false), "stable stock roster");
    Check(!IsAuthoritativeRoster(true, 0, false, true), "busy roster is incomplete");
    Check(!IsAuthoritativeRoster(true, 1, false, false), "extra registration is incomplete");
    Check(!IsAuthoritativeRoster(true, 0, true, false), "replacement roster is incomplete");
    Menu menu;
    menu.registryIndex = 27;
    menu.registrationId = 128;
    menu.name = "$Menu";
    menu.script = "TestScript";
    menu.form = 0xFE000123;
    menu.status = "complete";
    Page page;
    page.index = -1;
    page.status = "complete";
    page.options.push_back({ 5, "Setting", "$Key\n\"", -1, 4 });
    menu.pages.push_back(page);
    std::ostringstream output;
    WriteJson(output, *request, false, "External roster unverified", { menu }, "registered_instances", "manager state=BUSY; missing arrays");
    auto result = output.str();
    Check(result.find("\"roster_source\": \"registered_instances\"") != std::string::npos, "roster provenance");
    Check(result.find("manager state=BUSY") != std::string::npos, "manager state provenance");
    Check(result.find("\"registration_id\": 128") != std::string::npos, "raw registration id");
    Check(result.find("\"complete\": false") != std::string::npos, "partial roster");
    Check(result.find("\"registry_index\": 27") != std::string::npos, "registration slot");
    Check(result.find("\"form_id\": \"fe000123\"") != std::string::npos, "runtime form id");
    Check(result.find("\"index\": -1") != std::string::npos, "default page index");
    Check(result.find("$Key\\u000a\\\"") != std::string::npos, "JSON escaping");
    Check(result.find("\"key_code\": -1") != std::string::npos, "unbound raw key");
    std::ostringstream encoded;
    String(encoded, std::string("Valid: \xC3\xA9; invalid: \xFF"));
    Check(encoded.str() == "\"Valid: \xC3\xA9; invalid: \\u00ff\"", "valid UTF-8 JSON text");
}
