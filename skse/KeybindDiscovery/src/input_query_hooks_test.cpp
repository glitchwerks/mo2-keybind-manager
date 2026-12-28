#include "input_query_observer.h"

#include <stdexcept>
#include <string>

using namespace PassiveCapture::InputQueryHooks;

void Check(bool ok, const char* message)
{
    if (!ok) throw std::runtime_error(message);
}

int main()
{
    // A copied VM scatter-table span may contain unused entries. Finding the
    // requested interned type must never link a class or accept duplicates.
    const std::array<NativeTypeEntry, 4> entries{{
        {0, 0, 0}, {0x20, 0x200, 0x99}, {0x10, 0x100, 0x99}, {0, 0, 0},
    }};
    Check(FindExistingType(entries, 0x10, 2) == 0x100, "look up the one existing unlinked native class");
    Check(!FindExistingType(entries, 0x30, 2), "absent type cannot trigger linking");
    Check(!FindExistingType(entries, 0x10, 1), "reject inconsistent occupied count");
    auto duplicate = entries;
    duplicate[3] = {0x10, 0x300, 0x99};
    Check(!FindExistingType(duplicate, 0x10, 3), "reject ambiguous duplicate class entry");

    QueryBudget budget(2, 2);
    const QueryEvidence first{Query::is_key_pressed, 33, {}, {}, "ControlScript", "OnUpdate"};
    const QueryEvidence second{Query::is_key_pressed, 56, {}, {}, "ControlScript", "OnUpdate"};
    Check(budget.Admit(1, Query::is_key_pressed, 500) && budget.Record(1, first), "first query admitted");
    Check(budget.Admit(1, Query::is_key_pressed, 600) && !budget.Record(1, first), "same query deduplicated");
    Check(!budget.Admit(1, Query::is_key_pressed, 700), "polling burst bounded per query API");
    Check(budget.Admit(1, Query::get_mapped_key, 700), "polling does not starve different APIs");
    Check(budget.Admit(1, Query::is_key_pressed, 1500) && budget.Record(1, second), "new interval admits new key");
    Check(!budget.Admit(1, Query::get_mapped_control, 1500),
        "distinct observation capacity bounded");
    const auto old = budget.Counts();
    Check(old.recorded == 2 && old.duplicate == 1 && old.throttled == 1 && old.limit == 1,
        "sampling counters distinguish omission reasons");
    Check(budget.Admit(2, Query::is_key_pressed, 1500) && budget.Record(2, first), "dedup resets on new generation");
    Check(!budget.Admit(1, Query::is_key_pressed, 1500) && !budget.Record(1, second), "stale generation ignored");
    Check(budget.Counts().recorded == 1, "late generation cannot discard fresh observations");

    int calls = 0;
    int observed = 0;
    const auto result = ForwardQuery([&] { ++calls; return -1; }, [&](int value) {
        ++observed;
        Check(value == -1, "observer sees original sentinel result");
        throw std::runtime_error("diagnostic failure");
    });
    Check(result == -1 && calls == 1 && observed == 1, "observer cannot change result or repeat call");
    try {
        ForwardQuery([&]() -> int { ++calls; throw std::runtime_error("native failure"); },
            [&](int) { ++observed; });
        Check(false, "native exceptions propagate");
    } catch (const std::runtime_error& error) {
        Check(std::string(error.what()) == "native failure", "native exception preserved");
    }
    Check(calls == 2 && observed == 1, "failed native call does not produce observation");
}
