#pragma once

#include <array>
#include <compare>
#include <cstddef>
#include <cstdint>
#include <optional>
#include <set>
#include <span>
#include <string>

namespace PassiveCapture::InputQueryHooks
{
    struct NativeTypeEntry
    {
        std::uintptr_t key, type, next;
    };

    // BSTScatterTable marks occupied entries by a nonnull next pointer.
    // A bounded copied span avoids following any potentially corrupt chain.
    inline std::uintptr_t FindExistingType(std::span<const NativeTypeEntry> entries, std::uintptr_t key,
        std::size_t expectedOccupied) noexcept
    {
        if (!key || expectedOccupied > entries.size()) return 0;
        std::size_t occupied{};
        std::uintptr_t found{};
        for (const auto& entry : entries) {
            if (!entry.next) continue;
            if (!entry.key || !entry.type) return 0;
            ++occupied;
            if (entry.key == key) {
                if (found) return 0;
                found = entry.type;
            }
        }
        return occupied == expectedOccupied ? found : 0;
    }

    enum class Query { is_key_pressed, get_mapped_key, get_mapped_control };

    struct QueryEvidence
    {
        Query query;
        std::uint32_t key;
        std::optional<std::string> control;
        std::optional<std::uint32_t> device;
        std::string callerScript;
        std::string callerFunction;

        auto operator<=>(const QueryEvidence&) const = default;
    };

    struct SamplingCounts
    {
        std::size_t recorded{};
        std::size_t duplicate{};
        std::size_t throttled{};
        std::size_t limit{};
        std::size_t invalid{};
        std::size_t attributed{};
    };

    class QueryBudget
    {
    public:
        QueryBudget(std::size_t rate, std::size_t capacity) : rate_(rate), capacity_(capacity) {}

        void BeginLoad(std::uint64_t generation) noexcept
        {
            if (generation <= generation_) return;
            generation_ = generation;
            counts_ = {};
            intervals_ = {};
            seen_.clear();
        }

        // The owning sampler serializes all access. One busy API cannot use
        // another API's budget, and an old invocation cannot reset a new load.
        bool Admit(std::uint64_t generation, Query query, std::uint64_t tick) noexcept
        {
            if (generation < generation_) return false;
            BeginLoad(generation);
            if (seen_.size() >= capacity_) {
                ++counts_.limit;
                return false;
            }
            auto& interval = intervals_[static_cast<std::size_t>(query)];
            const auto second = tick / 1000;
            if (interval.second != second) interval = {second, 0};
            if (interval.attempted >= rate_) {
                ++counts_.throttled;
                return false;
            }
            ++interval.attempted;
            return true;
        }

        bool Record(std::uint64_t generation, const QueryEvidence& evidence)
        {
            if (generation != generation_) return false;
            if (seen_.contains(evidence)) {
                ++counts_.duplicate;
                return false;
            }
            if (seen_.size() >= capacity_) {
                ++counts_.limit;
                return false;
            }
            seen_.insert(evidence);
            ++counts_.recorded;
            if (!evidence.callerScript.empty() && !evidence.callerFunction.empty()) ++counts_.attributed;
            return true;
        }

        void Invalid(std::uint64_t generation) noexcept
        {
            if (generation == generation_) ++counts_.invalid;
        }

        SamplingCounts Counts() const noexcept { return counts_; }

    private:
        struct Interval
        {
            std::uint64_t second{};
            std::size_t attempted{};
        };

        std::size_t rate_;
        std::size_t capacity_;
        std::uint64_t generation_{};
        std::array<Interval, 3> intervals_{};
        std::set<QueryEvidence> seen_;
        SamplingCounts counts_;
    };

    template<class Invoke, class Observe>
    auto ForwardQuery(Invoke&& invoke, Observe&& observe)
    {
        const auto result = invoke();
        try {
            observe(result);
        } catch (...) {
        }
        return result;
    }
}
