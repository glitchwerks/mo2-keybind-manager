// Experimental SKSE recipient resolver for issue #101.
#include <RE/Skyrim.h>
#include <SKSE/SKSE.h>
#include "mcm_capture.h"
#include "passive_capture.h"
#include <spdlog/sinks/basic_file_sink.h>

#include <algorithm>
#include <charconv>
#include <filesystem>
#include <fstream>
#include <iomanip>
#include <memory>
#include <optional>
#include <set>
#include <string>
#include <vector>

SKSEPluginInfo(
    .Version = { 0, 3, 2, 0 },
    .Name = "KeybindDiscovery",
    .Author = "Keybind Manager",
    .RuntimeCompatibility = { REL::Version{ 1, 5, 97, 0 } }
);

namespace {
    const std::filesystem::path directory = "Data/SKSE/Plugins/KeybindDiscovery";
    constexpr std::size_t maxHandles = 4096;

    // CommonLib's logging facade uses spdlog's default logger. Install a
    // private file sink so the long-running capture can be monitored live.
    void InitializeLogging()
    {
        try {
            const auto logs = SKSE::log::log_directory();
            if (!logs) {
                return;
            }
            std::filesystem::create_directories(*logs);
            const auto path = *logs / "KeybindDiscovery.log";
            auto sink = std::make_shared<spdlog::sinks::basic_file_sink_mt>(path.string(), true);
            auto logger = std::make_shared<spdlog::logger>("KeybindDiscovery", sink);
            logger->set_level(spdlog::level::info);
            logger->flush_on(spdlog::level::info);
            spdlog::set_default_logger(std::move(logger));
            SKSE::log::info("KeybindDiscovery 0.3.2 initialized");
        } catch (const std::exception& error) {
            SKSE::log::error("Keybind discovery logging initialization: {}", error.what());
        }
    }

    struct Request {
        std::string digest;
        std::string save;
        std::set<RE::VMHandle> handles;
    };

    struct Recipient {
        RE::VMHandle saved;
        std::optional<RE::VMHandle> current;
        std::set<std::string> scripts;
    };

    std::optional<Request> pending;

    std::optional<Request> ReadRequest()
    {
        const auto path = directory / "request.txt";
        if (!std::filesystem::is_regular_file(path) || std::filesystem::file_size(path) > 100000) {
            return std::nullopt;
        }
        std::ifstream input(path);
        std::string header;
        Request request;
        if (!std::getline(input, header) || header != "KBM1" ||
            !std::getline(input, request.digest) || request.digest.size() != 64 ||
            request.digest.find_first_not_of("0123456789abcdef") != std::string::npos ||
            !std::getline(input, request.save) || request.save.empty() || request.save.size() > 512) {
            return std::nullopt;
        }
        for (std::string line; std::getline(input, line);) {
            RE::VMHandle handle{};
            auto [end, error] = std::from_chars(line.data(), line.data() + line.size(), handle, 16);
            if (line.size() != 16 || error != std::errc{} || end != line.data() + line.size() ||
                !request.handles.insert(handle).second || request.handles.size() > maxHandles) {
                return std::nullopt;
            }
        }
        if (!input.eof() || request.handles.empty()) {
            return std::nullopt;
        }
        return request;
    }

    // The exact saved handle is remapped by SKSE, including light indices.
    // The VM's attached-script map is read under its own lock; no script or
    // registration state is changed. ResolveHandle can decline stale handles.
    std::vector<Recipient> Resolve(const Request& request)
    {
        auto* vm = RE::BSScript::Internal::VirtualMachine::GetSingleton();
        const auto* serialization = SKSE::GetSerializationInterface();
        if (!vm || !serialization) {
            throw std::runtime_error("Papyrus VM or SKSE serialization unavailable");
        }
        std::vector<Recipient> recipients;
        recipients.reserve(request.handles.size());
        for (auto saved : request.handles) {
            auto& row = recipients.emplace_back(Recipient{ saved, std::nullopt, {} });
            RE::VMHandle current{};
            if (!serialization->ResolveHandle(saved, current)) {
                continue;
            }
            row.current = current;
            RE::BSSpinLockGuard lock(vm->attachedScriptsLock);
            auto attached = vm->attachedScripts.find(current);
            if (attached == vm->attachedScripts.end()) {
                continue;
            }
            for (const auto& object : attached->second) {
                if (object && object->IsValid()) {
                    const auto* type = object->GetTypeInfo();
                    if (type && type->GetName()) {
                        row.scripts.emplace(type->GetName());
                    }
                }
            }
        }
        return recipients;
    }

    // JSON names originate from the VM and save metadata. Escape all control
    // bytes, quotes and backslashes before writing them to the diagnostic file.
    void String(std::ostream& output, std::string_view value)
    {
        output << '"';
        for (unsigned char c : value) {
            if (c == '"' || c == '\\') {
                output << '\\' << static_cast<char>(c);
            } else if (c < 0x20) {
                output << "\\u00" << std::hex << std::setw(2) << std::setfill('0') << unsigned(c)
                       << std::dec;
            } else {
                output << static_cast<char>(c);
            }
        }
        output << '"';
    }

    void Handle(std::ostream& output, RE::VMHandle handle)
    {
        output << '"' << std::hex << std::setw(16) << std::setfill('0') << handle << std::dec << '"';
    }

    void WriteReport(const Request& request, const std::vector<Recipient>& recipients)
    {
        const auto path = directory / "runtime.json";
        const auto temporary = directory / "runtime.json.tmp";
        std::ofstream output(temporary, std::ios::binary | std::ios::trunc);
        output.exceptions(std::ios::badbit | std::ios::failbit);
        output << "{\n  \"schema\": 1,\n  \"cosave_sha256\": ";
        String(output, request.digest);
        output << ",\n  \"save_name\": ";
        String(output, request.save);
        output << ",\n  \"runtime_version\": \"1.5.97\",\n  \"recipients\": [";
        bool first = true;
        for (const auto& row : recipients) {
            if (!first) {
                output << ',';
            }
            first = false;
            output << "\n    {\"saved_handle\": ";
            Handle(output, row.saved);
            output << ", \"runtime_handle\": ";
            if (row.current) {
                Handle(output, *row.current);
            } else {
                output << "null";
            }
            output << ", \"scripts\": [";
            bool firstScript = true;
            for (const auto& script : row.scripts) {
                if (!firstScript) {
                    output << ", ";
                }
                firstScript = false;
                String(output, script);
            }
            output << "]}";
        }
        output << "\n  ]\n}\n";
        output.close();
        // Both files are private diagnostics in this plugin's directory.
        std::filesystem::rename(temporary, path);
    }

    void OnMessage(SKSE::MessagingInterface::Message* message)
    {
        const bool suppressMcm = PassiveCapture::OnMessage(message);
        McmCapture::OnMessage(message, suppressMcm);
        // Passive ownership also excludes the earlier recipient resolver:
        // a leftover active request must never touch the VM during this
        // observation window or after its load failed.
        if (suppressMcm) {
            pending.reset();
            return;
        }
        try {
            if (message->type == SKSE::MessagingInterface::kPreLoadGame) {
                pending.reset();
                auto request = ReadRequest();
                if (request && message->data && message->dataLen <= 512) {
                    std::string save(static_cast<const char*>(message->data), message->dataLen);
                    if (std::filesystem::path(save).stem().string() == request->save ||
                        save == request->save) {
                        pending = std::move(request);
                    }
                }
            } else if (message->type == SKSE::MessagingInterface::kPostLoadGame) {
                auto request = std::exchange(pending, std::nullopt);
                // SKSE encodes the successful-load flag in the pointer itself.
                if (request && message->data) {
                    WriteReport(*request, Resolve(*request));
                }
            }
        } catch (const std::exception& error) {
            SKSE::log::error("Keybind discovery: {}", error.what());
        }
    }
}

SKSEPluginLoad(const SKSE::LoadInterface* skse)
{
    if (skse->RuntimeVersion() != REL::Version{ 1, 5, 97, 0 }) {
        return false;
    }
    SKSE::Init(skse);
    InitializeLogging();
    if (!SKSE::GetMessagingInterface()->RegisterListener("SKSE", OnMessage)) return false;
    PassiveCapture::Initialize(*skse);
    return true;
}
