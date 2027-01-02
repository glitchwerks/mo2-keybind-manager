#include "passive_protocol.h"
#include "engine_task_identity.h"
#include "registration_observer.h"

#include <array>
#include <sstream>
#include <stdexcept>
#include <thread>

using namespace PassiveCapture;

void Check(bool ok, const char* message)
{
    if (!ok) {
        throw std::runtime_error(message);
    }
}

int main()
{
    const auto text = "KBM-PASSIVE1\n" + std::string(32, 'a') + "\n" +
                      std::string(64, 'b') + "\n" + std::string(64, 'c') + "\n" +
                      std::string(64, 'd') + "\n" + std::string(64, 'e') + "\n" +
                      std::string(64, 'f') + "\nSave123\n0000000000000123\n";
    std::istringstream input(text);
    auto request = ParseRequest(input);
    Check(request && request->save == "Save123" && request->handles.size() == 1,
          "explicit passive request and handle");
    std::istringstream duplicate(text + "0000000000000123\n");
    Check(!ParseRequest(duplicate), "reject duplicate requested handles");
    std::istringstream extra(text + "not-a-handle\n");
    Check(!ParseRequest(extra), "reject trailing malformed handle");
    std::istringstream path(text.substr(0, text.find("Save123")) + "../Save123\n");
    Check(!ParseRequest(path), "reject file path in save name");

    Session session("session-a", 3);
    Check(!session.Publish(0, Event{Kind::registration_change, Operation::register_key}),
          "do not collect without a matching load");
    auto first = session.PreLoad(request);
    Check(!session.Publish(first, Event{Kind::registration_change, Operation::register_key}),
          "do not collect during load");
    Check(session.PostLoad(false) && !session.Loaded(), "matched failed load");
    Check(!session.Publish(first, Event{Kind::registration_change, Operation::register_key}),
          "failed load cannot publish");
    const auto second = session.PreLoad(request);
    Check(second > first && session.PostLoad(true), "successful load generation");
    Check(!session.Publish(first, Event{Kind::registration_change, Operation::register_key}),
          "ignore stale generation");
    Event registered{Kind::registration_change, Operation::register_key};
    registered.receiver = 0x123;
    registered.rawKey = 42;
    Check(session.Publish(second, registered), "record genuine registration");
    Check(session.Publish(second, registered), "duplicate calls remain observations");
    Event cleared{Kind::registration_change, Operation::unregister_all_keys};
    cleared.receiver = 0x123;
    Check(session.Publish(second, cleared), "unregister-all operation");
    Check(!session.Publish(second, registered) && session.Dropped() == 1, "bounded buffer");
    Check(session.Events()[0].seq == 1 && session.Events()[2].seq == 3,
          "monotonic observation sequence");
    Check(session.Events()[2].event.operation == Operation::unregister_all_keys,
          "clear distinct from key value");

    std::ostringstream output;
    WriteJson(output, session, "1.5.97", "2.0.20", {
        {"registration_hook", "unavailable", "ABI not proven"},
    });
    auto json = output.str();
    Check(json.find("\"schema\": \"KBM-PASSIVE1\"") != std::string::npos, "schema");
    Check(json.find("\"complete\": false") != std::string::npos, "incomplete on drop");
    Check(json.find("\"dropped_events\": 1") != std::string::npos, "report drops");
    Check(json.find("unregister_all_keys") != std::string::npos, "operation persisted");
    Check(json.find("\"receiver_handle\": \"0000000000000123\"") != std::string::npos,
          "stable recipient representation");
    Check(json.find("\"raw_key\": null") != std::string::npos, "unregister all has no key");
    Check(json.find("ABI not proven") != std::string::npos, "capability status");
    session.PreLoad(std::nullopt);
    Check(!session.PostLoad(true) && session.Events().empty(), "unmatched load clears old state");

    Lifecycle lifecycle("session-b");
    const auto generation = lifecycle.BeginLoad();
    Check(lifecycle.SuppressMcm(), "request selection initially fails closed");
    Check(lifecycle.SelectRequest(generation, true, request), "select matching passive request");
    auto load = lifecycle.FinishLoad(true, 42);
    Check(load.suppressMcm && load.generation == generation, "matched passive load suppresses MCM");
    const auto duplicatePost = lifecycle.FinishLoad(true);
    Check(duplicatePost.suppressMcm && !duplicatePost.generation, "duplicate post-load remains suppressed");
    auto snapshot = lifecycle.Snapshot(generation);
    Check(snapshot && snapshot->Loaded(), "copy the current session after load");
    Check(lifecycle.CanRead(generation, 42), "successful post-load thread can read its generation");
    Check(!lifecycle.CanRead(generation, 43), "different task thread cannot read game memory");
    Check(!lifecycle.CanRead(generation, 0), "unverified thread cannot read game memory");
    const auto next = lifecycle.BeginLoad();
    Check(!lifecycle.IsCurrent(generation) && !lifecycle.Snapshot(generation), "new load invalidates old task");
    Check(!lifecycle.CanRead(generation, 42), "old load thread cannot read superseded state");
    Check(!lifecycle.SelectRequest(generation, false, request), "stale request selection cannot change new load");
    Check(lifecycle.SuppressMcm(), "stale selection does not enable lab capture");
    Check(lifecycle.SelectRequest(next, true, std::nullopt), "malformed passive request selects passive mode");
    load = lifecycle.FinishLoad(true);
    Check(load.suppressMcm && !load.generation, "malformed passive request blocks lab capture");
    const auto ordinary = lifecycle.BeginLoad();
    Check(lifecycle.SelectRequest(ordinary, false, std::nullopt), "absence selects existing lab behavior");
    Check(!lifecycle.FinishLoad(true).suppressMcm, "absence does not suppress lab capture");

    const auto early = lifecycle.BeginLoad();
    Check(lifecycle.FinishLoad(true).suppressMcm, "post-load during request parsing fails closed");
    Check(!lifecycle.SelectRequest(early, false, std::nullopt), "late request selection cannot re-enable lab");
    const auto replay = lifecycle.BeginLoad();
    Check(lifecycle.SelectRequest(replay, true, request), "existing request id is consumed");
    load = lifecycle.FinishLoad(true);
    Check(load.suppressMcm && !load.generation, "do not repeat consumed request id");

    request->id = std::string(32, '2');
    const auto failed = lifecycle.BeginLoad();
    Check(lifecycle.SelectRequest(failed, true, request), "select a new request");
    Check(lifecycle.FinishLoad(false, 42).generation == failed, "failed load has report metadata");
    Check(!lifecycle.CanRead(failed, 42), "failed load cannot authorize memory reads");

    // Record invocations from their selected load, including early
    // OnPlayerLoadGame work, without admitting an event across generations.
    Lifecycle observed("session-c");
    Check(!observed.BeginInvocation(), "no request means no callback observation");
    const auto observedGeneration = observed.BeginLoad();
    Check(!observed.BeginInvocation(), "request still being selected");
    Check(observed.SelectRequest(observedGeneration, true, request), "select observer request");
    auto during = observed.BeginInvocation();
    Check(during && during->duringLoad && during->generation == observedGeneration,
          "capture phase at native callback entry");
    Event invocation{Kind::registration_change, Operation::register_key};
    invocation.rawKey = 0xFFFFFFFF;
    invocation.receiverPresent = true;
    invocation.receiverFormId = 0x12345678;
    invocation.declaringScript = "Form";
    invocation.function = "RegisterForKey";
    Check(observed.PublishInvocation(*during, invocation), "capture during selected pre-load");
    Check(!observed.Snapshot(observedGeneration), "pending load cannot report");
    Check(observed.FinishLoad(true, 42).generation == observedGeneration, "successful load retains early callbacks");
    auto after = observed.BeginInvocation();
    Check(after && !after->duringLoad, "post-load phase at entry");
    Check(observed.PublishInvocation(*after, invocation), "capture after successful load");
    Check(observed.PublishInvocation(*during, invocation), "callback entering during load may return after load");
    Check(observed.DropInvocation(*after), "account for an unreadable or oversized argument");
    const auto complete = observed.Snapshot(observedGeneration);
    Check(complete && complete->Events().size() == 3 && complete->Dropped() == 1,
          "owned callback events are retained with drop counts");
    Check(complete->Events()[0].event.duringLoad == true &&
          complete->Events()[1].event.duringLoad == false &&
          complete->Events()[2].event.duringLoad == true, "retain entry phase");
    std::ostringstream invocations;
    WriteJson(invocations, *complete, "1.5.97", "2.0.20", {});
    Check(invocations.str().find("\"plugin_version\": \"0.3.3\"") != std::string::npos, "hook build contract");
    Check(invocations.str().find("\"raw_key\": 4294967295") != std::string::npos, "preserve unsigned raw key bits");
    Check(invocations.str().find("\"receiver_form_id\": 305419896") != std::string::npos,
          "preserve actual form ID separately from handle");
    Check(invocations.str().find("\"receiver_present\": true") != std::string::npos,
          "receiver argument status");
    Check(invocations.str().find("\"during_load\": true") != std::string::npos,
          "serialize entry phase");
    Check(invocations.str().find("\"receiver_handle\": null") != std::string::npos,
          "do not infer a VM handle from a form ID");
    const auto failedGeneration = observed.BeginLoad();
    Check(!observed.PublishInvocation(*after, invocation), "discard a returning stale callback");
    request->id = std::string(32, '3');
    Check(observed.SelectRequest(failedGeneration, true, request), "select another load");
    auto doomed = observed.BeginInvocation();
    Check(doomed && observed.PublishInvocation(*doomed, invocation), "pending load buffered callback");
    Check(observed.DropInvocation(*doomed), "pending load drop");
    Check(observed.FinishLoad(false, 42).generation == failedGeneration, "failed load metadata");
    const auto rejected = observed.Snapshot(failedGeneration);
    Check(rejected && rejected->Events().empty() && rejected->Dropped() == 0,
          "failed load discards every pending event and drop");
    Check(!observed.BeginInvocation() && !observed.PublishInvocation(*doomed, invocation),
          "failed load is never observed");

    // For a generation selected by the caller, concurrent callbacks can
    // publish independent copied observations without racing sequence numbers.
    const auto concurrentGeneration = observed.BeginLoad();
    request->id = std::string(32, '4');
    Check(observed.SelectRequest(concurrentGeneration, true, request), "select concurrent request");
    Check(observed.FinishLoad(true, 42).generation == concurrentGeneration, "concurrent loaded");
    auto publishCalls = [&]() {
        for (int i = 0; i < 100; ++i) {
            auto token = observed.BeginInvocation();
            Check(token && observed.PublishInvocation(*token, invocation), "publish concurrent callback");
        }
    };
    std::thread firstThread(publishCalls), secondThread(publishCalls);
    firstThread.join();
    secondThread.join();
    const auto combined = observed.Snapshot(concurrentGeneration);
    Check(combined && combined->Events().size() == 200, "every copied callback published");
    for (std::size_t i = 0; i < combined->Events().size(); ++i) {
        Check(combined->Events()[i].seq == i + 1, "monotonic concurrent sequence");
    }

    int forwards = 0;
    int observations = 0;
    ForwardObserved(
        [] { return std::optional{42}; },
        [&] { ++forwards; },
        [&](int value) { Check(forwards == 1 && value == 42, "observe after the original"); ++observations; });
    Check(forwards == 1 && observations == 1, "original runs once and observer receives value");
    ForwardObserved(
        []() -> std::optional<int> { throw std::runtime_error("prepare failed"); },
        [&] { ++forwards; },
        [&](int) { ++observations; });
    Check(forwards == 2 && observations == 1, "observer preparation failure preserves original");
    ForwardObserved(
        [] { return std::optional{42}; },
        [&] { ++forwards; },
        [](int) { throw std::runtime_error("publish failed"); });
    Check(forwards == 3, "publication failure preserves original");
    try {
        ForwardObserved(
            [] { return std::optional{42}; },
            [&] { ++forwards; throw std::runtime_error("original failed"); },
            [&](int) { ++observations; });
        Check(false, "original exception must propagate");
    } catch (const std::runtime_error& error) {
        Check(std::string_view(error.what()) == "original failed", "original exception preserved");
    }
    Check(forwards == 4 && observations == 1, "failed original never publishes a forwarded result");

    Lifecycle metadata("session-d");
    const auto metadataGeneration = metadata.BeginLoad();
    Check(metadata.SelectRequest(metadataGeneration, true, request), "metadata load selected");
    Event descriptor{Kind::native_descriptor, Operation::descriptor};
    descriptor.declaringScript = "Form";
    descriptor.function = "RegisterForKey";
    const std::array descriptors{descriptor};
    Check(metadata.FinishLoad(true, 42, descriptors).generation == metadataGeneration,
          "finish load publishes registration metadata in same critical section");
    const auto metadataSnapshot = metadata.Snapshot(metadataGeneration);
    Check(metadataSnapshot && metadataSnapshot->Events().size() == 1 &&
          metadataSnapshot->Events()[0].event.kind == Kind::native_descriptor,
          "first report always has the boot metadata");

    Session reserved("session-e", 20);
    const auto reservedGeneration = reserved.PreLoad(request);
    const auto reservedToken = reserved.BeginInvocation();
    Check(reservedToken && reserved.PublishInvocation(*reservedToken, invocation) &&
          reserved.PublishInvocation(*reservedToken, invocation) &&
          !reserved.PublishInvocation(*reservedToken, invocation), "reserve eighteen descriptor slots");
    Check(reserved.PostLoad(true), "bounded load succeeds");
    for (int i = 0; i < 18; ++i) {
        Check(reserved.Publish(reservedGeneration, descriptor), "retain every descriptor after full call buffer");
    }
    Check(reserved.Events().size() == 20 && reserved.Dropped() == 1, "record capacity and dropped invocations");

    // A registry snapshot describes membership, rather than an attempted
    // registration. The snapshot is appended to a copy of the session.
    auto report = metadata.Snapshot(metadataGeneration);
    Event member{Kind::registration_snapshot, Operation::subscription};
    member.rawKey = 42;
    member.receiver = 0x4321;
    Check(report && report->Publish(metadataGeneration, member), "append an owned membership row");
    std::ostringstream membership;
    WriteJson(membership, *report, "1.5.97", "2.0.20", {
        {"registration_snapshot", "observed", "both maps sampled"},
    });
    Check(membership.str().find("\"kind\": \"registration_snapshot\"") != std::string::npos &&
          membership.str().find("\"operation\": \"subscription\"") != std::string::npos,
          "registry membership has distinct wire semantics");
    Check(metadata.Snapshot(metadataGeneration)->Events().size() == 1,
          "membership rows do not accumulate in the underlying lifecycle");
    EngineTaskIdentity mainThread{1, 2, 42, {}};
    Check(mainThread.MatchesGameWindow(42, 42, 10, 10) &&
          mainThread.MatchesGameWindow(41, 42, 10, 10), "corroborate game identity from a queued worker task");
    Check(!mainThread.MatchesGameWindow(41, 43, 10, 10) &&
          !mainThread.MatchesGameWindow(0, 42, 10, 10) &&
          !mainThread.MatchesGameWindow(42, 42, 10, 11), "reject incorrect or absent window identity");
    auto resetting = mainThread;
    resetting.flags[1] = 1;
    Check(!resetting.MatchesGameWindow(42, 42, 10, 10), "reject engine reset boundary");
    auto changed = mainThread;
    changed.window = 3;
    Check(!mainThread.SameIdentity(changed), "reject replacement Main identity");
    Event query{Kind::input_query, Operation::query};
    query.rawKey = 33;
    query.declaringScript = "Input";
    query.function = "IsKeyPressed";
    Check(report->Publish(metadataGeneration, query), "append input query evidence");
    Event listener{Kind::native_listener, Operation::listener};
    listener.nativeModule = "Example.dll";
    listener.listenerIndex = 0;
    Check(report->Publish(metadataGeneration, listener), "append native listener evidence");
    std::ostringstream runtimeEvidence;
    WriteJson(runtimeEvidence, *report, "1.5.97", "2.0.20", {});
    Check(runtimeEvidence.str().find("\"kind\": \"input_query\"") != std::string::npos &&
          runtimeEvidence.str().find("\"native_module\": \"Example.dll\"") != std::string::npos &&
          runtimeEvidence.str().find("\"listener_index\": 0") != std::string::npos,
          "runtime observations have distinct wire semantics");

    // Refresh the sampled registry after the load even if no script calls
    // one of the hooked registration APIs. A newer load replaces its timer.
    RefreshSchedule timer;
    const auto now = RefreshSchedule::Clock::time_point{};
    timer.Begin(1, now, true);
    Check(!timer.TakeDue(now + std::chrono::seconds(4)), "do not refresh before deadline");
    Check(timer.TakeDue(now + std::chrono::seconds(5)) == 1, "first delayed refresh");
    Check(!timer.TakeDue(now + std::chrono::seconds(6)), "one refresh per deadline");
    timer.Begin(2, now + std::chrono::seconds(10), true);
    Check(timer.TakeDue(now + std::chrono::seconds(15)) == 2, "new generation replaces scheduled refresh");
    Check(timer.TakeDue(now + std::chrono::seconds(55)) == 2 && !timer.Next(),
          "coalesce missed deadlines and exhaust bounded refresh schedule");
    timer.Begin(3, now, false);
    Check(!timer.Next() && !timer.Age(3, now), "failed load has no refresh timer");
}
