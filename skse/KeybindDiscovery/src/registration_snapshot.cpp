#include "registration_snapshot.h"
#include "registration_snapshot_reader.h"
#include "registration_hooks.h"

#include <Windows.h>
#include <intrin.h>

namespace PassiveCapture::RegistrySnapshot
{
    namespace {
        // Matching official 2.0.20 binary: KEYR Save at 0x19400 passes
        // g_inputKeyEventRegs (0x134FA0) to the serializer at 0x1A820;
        // CTLR Save at 0x19421 passes g_inputControlEventRegs (0x134FB8)
        // to 0x1AE00. Each holder is SimpleLock + native std::map.
        constexpr std::uintptr_t keyRegistry = 0x134FA0;
        constexpr std::uintptr_t controlRegistry = 0x134FB8;
        constexpr std::size_t holderBytes = 0x18;

        struct NativeLock
        {
            volatile LONG owner;
            volatile LONG count;
        };
        static_assert(sizeof(NativeLock) == 8);

        class TryLock
        {
        public:
            explicit TryLock(NativeLock& lock) noexcept : lock_(lock)
            {
                // Match SimpleLock::Lock's uncontended acquire (0x5CE0)
                // without spinning or recursively acquiring an owned lock.
                acquired_ = InterlockedCompareExchange(&lock_.count, 1, 0) == 0;
                if (acquired_) {
                    lock_.owner = static_cast<LONG>(GetCurrentThreadId());
                    _mm_sfence();
                }
            }

            ~TryLock()
            {
                if (acquired_) {
                    // The SDK release resets owner before exposing count=0.
                    // No engine functions run while held, so count stays 1.
                    lock_.owner = 0;
                    _mm_mfence();
                    InterlockedCompareExchange(&lock_.count, 0, 1);
                }
            }

            TryLock(const TryLock&) = delete;
            TryLock& operator=(const TryLock&) = delete;
            bool Acquired() const noexcept { return acquired_; }

        private:
            NativeLock& lock_;
            bool acquired_{};
        };

        bool ValidHolder(std::uintptr_t module, std::uintptr_t address) noexcept
        {
            MEMORY_BASIC_INFORMATION info{};
            if (address % alignof(NativeLock) || !VirtualQuery(reinterpret_cast<const void*>(address), &info, sizeof(info)) ||
                info.State != MEM_COMMIT || info.Type != MEM_IMAGE ||
                reinterpret_cast<std::uintptr_t>(info.AllocationBase) != module ||
                (info.Protect & (PAGE_GUARD | PAGE_NOACCESS)) || !(info.Protect & (PAGE_READWRITE | PAGE_WRITECOPY))) {
                return false;
            }
            const auto base = reinterpret_cast<std::uintptr_t>(info.BaseAddress);
            return address >= base && address - base <= info.RegionSize && holderBytes <= info.RegionSize - (address - base);
        }

        bool ReadMemory(std::uintptr_t address, void* destination, std::size_t bytes) noexcept
        {
            SIZE_T copied{};
            return ReadProcessMemory(GetCurrentProcess(), reinterpret_cast<const void*>(address), destination, bytes, &copied) &&
                copied == bytes;
        }

        bool ValidControlText(std::string_view name) noexcept
        {
            return name.empty() || MultiByteToWideChar(CP_UTF8, MB_ERR_INVALID_CHARS, name.data(),
                static_cast<int>(name.size()), nullptr, 0) > 0;
        }

        struct MapStatus
        {
            std::string state;
            std::size_t copied{};
        };

        MapStatus ReadMap(Session& session, std::uintptr_t module, std::uintptr_t rva, bool controls)
        {
            const auto address = module + rva;
            if (!ValidHolder(module, address)) return {"invalid_holder"};
            std::vector<RawMembership> rows(maxEvents - session.Events().size());
            CopyResult result;
            bool timedOut = false;
            {
                TryLock lock(*reinterpret_cast<NativeLock*>(address));
                if (!lock.Acquired()) return {"busy"};
                // The native lock is shared with event dispatch and VM
                // registration. Bound traversal time in addition to rows,
                // and defer to the next refresh if the budget is exhausted.
                const auto deadline = std::chrono::steady_clock::now() + std::chrono::milliseconds(25);
                const auto read = [&](std::uintptr_t pointer, void* destination, std::size_t bytes) {
                    if (std::chrono::steady_clock::now() >= deadline) {
                        timedOut = true;
                        return false;
                    }
                    return ReadMemory(pointer, destination, bytes);
                };
                result = CopyMap(read, address, controls, rows);
            }
            if (timedOut) return {"time_budget"};
            if (result.invalid) return {"invalid_tree_or_payload"};
            rows.resize(result.count);

            // Control keys are interned pointers in the native map. Verify
            // textual membership uniqueness after copying; foreign/invalid
            // UTF-8 or duplicates must never poison the wire report.
            if (controls) {
                std::set<std::pair<std::string_view, std::uint64_t>> seen;
                for (const auto& row : rows) {
                    const std::string_view name(row.control.data());
                    if (!ValidControlText(name) || !seen.emplace(name, row.handle).second) {
                        return {"invalid_control_text_or_duplicate"};
                    }
                }
            }

            std::size_t published{};
            for (const auto& row : rows) {
                Event event{Kind::registration_snapshot, Operation::subscription};
                event.receiver = row.handle;
                if (controls) {
                    event.control = row.control.data();
                    event.detail = "SKSE control registry membership at snapshot; recipient is current raw VM handle";
                } else {
                    event.rawKey = row.rawKey;
                    event.detail = "SKSE key registry membership at snapshot; recipient is current raw VM handle";
                }
                if (session.Publish(session.Generation(), event)) ++published;
            }
            return {result.complete && published == result.count ? "observed" : "partial", published};
        }
    }

    Capability Capture(Session& session, std::optional<std::uint64_t> ageMilliseconds)
    {
        if (!session.Loaded()) return {"registration_snapshot", "unavailable", "Save load failed"};
        const auto module = RegistrationHooks::VerifiedModule();
        if (!module) return {"registration_snapshot", "unavailable", "Unvalidated SKSE 2.0.20 release module"};

        const auto keys = ReadMap(session, module, keyRegistry, false);
        const auto controls = ReadMap(session, module, controlRegistry, true);
        const bool complete = keys.state == "observed" && controls.state == "observed";
        const bool sampled = keys.state == "observed" || keys.state == "partial" ||
            controls.state == "observed" || controls.state == "partial";
        auto detail = "key=" + keys.state + "(" + std::to_string(keys.copied) + "); control=" +
            controls.state + "(" + std::to_string(controls.copied) + ")";
        if (ageMilliseconds) detail += "; age_ms=" + std::to_string(*ageMilliseconds);
        detail += "; maps sampled separately under their native locks; membership does not identify actions";
        return {"registration_snapshot", complete ? "observed" : sampled ? "partial" : "unavailable", std::move(detail)};
    }
}
