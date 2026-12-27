#include "passive_protocol.h"

#include <sstream>
#include <stdexcept>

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
}
