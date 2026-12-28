#pragma once

#include "mcm_protocol.h"

#include <algorithm>
#include <array>
#include <charconv>
#include <chrono>
#include <cstdint>
#include <mutex>
#include <set>
#include <span>
#include <utility>

namespace PassiveCapture
{
    inline constexpr std::size_t maxEvents = 4096;
    inline constexpr std::size_t registrationDescriptors = 18;
    inline constexpr std::size_t maxHandles = 4096;
    inline constexpr std::size_t maxEventText = 384;
    inline constexpr std::size_t maxConsumedRequests = 1024;
    inline constexpr std::size_t maxReportBytes = 16 * 1024 * 1024;

    struct Request
    {
        std::string id;
        std::string profile;
        std::string loadOrder;
        std::string source;
        std::string essDigest;
        std::string cosaveDigest;
        std::string save;
        std::set<std::uint64_t> handles;
    };

    inline std::optional<Request> ParseRequest(std::istream& input)
    {
        std::string header;
        Request request;
        if (!std::getline(input, header) || header != "KBM-PASSIVE1" ||
            !std::getline(input, request.id) || !McmCapture::LowerHex(request.id, 32) ||
            !std::getline(input, request.profile) || !McmCapture::LowerHex(request.profile, 64) ||
            !std::getline(input, request.loadOrder) || !McmCapture::LowerHex(request.loadOrder, 64) ||
            !std::getline(input, request.source) || !McmCapture::LowerHex(request.source, 64) ||
            !std::getline(input, request.essDigest) || !McmCapture::LowerHex(request.essDigest, 64) ||
            !std::getline(input, request.cosaveDigest) || !McmCapture::LowerHex(request.cosaveDigest, 64) ||
            !std::getline(input, request.save) || request.save.empty() || request.save.size() > 512 ||
            request.save.find_first_of("/\\:") != request.save.npos || request.save == "." || request.save == "..") {
            return std::nullopt;
        }
        for (unsigned char c : request.save) {
            if (c < 0x20) {
                return std::nullopt;
            }
        }
        for (std::string line; std::getline(input, line);) {
            std::uint64_t handle{};
            const auto [end, error] = std::from_chars(line.data(), line.data() + line.size(), handle, 16);
            if (!McmCapture::LowerHex(line, 16) || error != std::errc{} || end != line.data() + line.size() ||
                !request.handles.insert(handle).second || request.handles.size() > maxHandles) {
                return std::nullopt;
            }
        }
        return input.eof() ? std::optional{ std::move(request) } : std::nullopt;
    }

    enum class Kind { registration_change, recipient, control_map, native_descriptor, registration_snapshot,
        input_query, native_listener };
    enum class Operation {
        register_key, unregister_key, unregister_all_keys,
        register_control, unregister_control, unregister_all_controls,
        resolve, mapping, descriptor, subscription, query, listener
    };

    struct Event
    {
        Kind kind;
        Operation operation;
        std::optional<std::uint64_t> savedHandle;
        std::optional<std::uint64_t> receiver;
        std::optional<bool> receiverPresent;
        std::optional<std::uint32_t> receiverFormId;
        std::optional<std::uint32_t> receiverAliasId;
        std::optional<bool> duringLoad;
        std::optional<std::string> attachedScript;
        std::optional<std::string> callerScript;
        std::optional<std::string> callerFunction;
        std::optional<std::uint32_t> rawKey;
        std::optional<std::string> control;
        std::optional<std::uint32_t> context;
        std::optional<std::uint32_t> device;
        std::optional<std::uint32_t> rawModifier;
        std::optional<std::int32_t> indexInContext;
        std::optional<bool> remappable;
        std::optional<bool> linked;
        std::optional<std::uint32_t> groupFlags;
        std::optional<std::string> declaringScript;
        std::optional<std::string> function;
        std::optional<bool> native;
        std::optional<bool> isStatic;
        std::optional<std::uint32_t> parameterCount;
        std::optional<std::uint32_t> parameterType;
        std::optional<std::uint32_t> returnType;
        std::optional<std::uint32_t> queryDevice;
        std::optional<std::string> nativeModule;
        std::optional<std::uint32_t> listenerIndex;
        std::optional<std::string> detail;
    };

    struct Observation
    {
        std::uint64_t seq;
        Event event;
    };

    struct Capability
    {
        std::string name;
        std::string status;
        std::string detail;
    };

    struct Invocation
    {
        std::uint64_t generation;
        bool duringLoad;
    };

    // One immediate report plus three bounded refreshes capture restored and
    // settled registry membership even when no callback triggers another write.
    // The report worker owns this timer under its own scheduling mutex.
    class RefreshSchedule
    {
    public:
        using Clock = std::chrono::steady_clock;

        void Begin(std::uint64_t generation, Clock::time_point now, bool loaded) noexcept
        {
            generation_ = loaded ? std::optional{generation} : std::nullopt;
            started_ = now;
            next_ = 0;
        }

        std::optional<Clock::time_point> Next() const noexcept
        {
            if (!generation_ || next_ == delays.size()) return std::nullopt;
            return started_ + delays[next_];
        }

        std::optional<std::uint64_t> TakeDue(Clock::time_point now) noexcept
        {
            std::optional<std::uint64_t> result;
            while (auto deadline = Next()) {
                if (now < *deadline) break;
                ++next_;
                result = generation_;
            }
            return result;
        }

        std::optional<std::uint64_t> Age(std::uint64_t generation, Clock::time_point now) const noexcept
        {
            if (generation_ != generation || now < started_) return std::nullopt;
            return static_cast<std::uint64_t>(std::chrono::duration_cast<std::chrono::milliseconds>(now - started_).count());
        }

    private:
        static constexpr std::array delays{std::chrono::seconds(5), std::chrono::seconds(20), std::chrono::seconds(45)};
        std::optional<std::uint64_t> generation_;
        Clock::time_point started_{};
        std::size_t next_{};
    };

    // The lifecycle serializes session changes and callback publication.
    // A report writer receives a copy and never reads game memory.
    class Session
    {
    public:
        explicit Session(std::string id, std::size_t capacity = maxEvents) :
            id_(std::move(id)), capacity_(capacity < maxEvents ? capacity : maxEvents)
        {
            events_.reserve(capacity_);
        }

        std::uint64_t PreLoad(std::optional<Request> request)
        {
            ++generation_;
            request_ = std::move(request);
            loaded_ = false;
            pending_ = true;
            events_.clear();
            registrationCount_ = 0;
            dropped_ = 0;
            nextSequence_ = 1;
            return generation_;
        }

        bool PostLoad(bool success) noexcept
        {
            if (!pending_) {
                return false;
            }
            pending_ = false;
            loaded_ = success && request_.has_value();
            if (!loaded_) {
                events_.clear();
                registrationCount_ = 0;
                dropped_ = 0;
                nextSequence_ = 1;
            }
            return request_.has_value();
        }

        bool SelectRequest(std::uint64_t generation, std::optional<Request> request)
        {
            if (!CanSelectRequest(generation)) return false;
            request_ = std::move(request);
            return true;
        }

        bool CanSelectRequest(std::uint64_t generation) const noexcept
        {
            return generation == generation_ && pending_;
        }

        bool Publish(std::uint64_t generation, const Event& event) noexcept
        {
            if (!loaded_ || generation != generation_) {
                return false;
            }
            return Append(event);
        }

        std::optional<Invocation> BeginInvocation() const noexcept
        {
            if (!request_ || (!pending_ && !loaded_)) return std::nullopt;
            return Invocation{generation_, pending_};
        }

        bool PublishInvocation(const Invocation& invocation, Event event) noexcept
        {
            if (!CanPublishInvocation(invocation)) return false;
            event.duringLoad = invocation.duringLoad;
            // Keep room for the independently copied bootstrap
            // descriptors even if callbacks fill the pending load buffer.
            const auto reserved = std::min(capacity_, registrationDescriptors);
            if (registrationCount_ >= capacity_ - reserved) {
                ++dropped_;
                return false;
            }
            if (!Append(event)) return false;
            ++registrationCount_;
            return true;
        }

        bool DropInvocation(const Invocation& invocation) noexcept
        {
            if (!CanPublishInvocation(invocation)) return false;
            ++dropped_;
            return true;
        }

        bool Loaded() const noexcept { return loaded_; }
        std::uint64_t Generation() const noexcept { return generation_; }
        std::uint64_t Dropped() const noexcept { return dropped_; }
        const std::string& Id() const noexcept { return id_; }
        const std::optional<Request>& CurrentRequest() const noexcept { return request_; }
        const std::vector<Observation>& Events() const noexcept { return events_; }

    private:
        bool CanPublishInvocation(const Invocation& invocation) const noexcept
        {
            return invocation.generation == generation_ && request_ &&
                (loaded_ || (pending_ && invocation.duringLoad));
        }

        bool Append(const Event& event) noexcept
        {
            auto size = [](const std::optional<std::string>& field) { return field ? field->size() : 0; };
            const auto textLength = size(event.attachedScript) + size(event.callerScript) +
                size(event.callerFunction) + size(event.control) + size(event.declaringScript) +
                size(event.function) + size(event.nativeModule) + size(event.detail);
            if (events_.size() == capacity_ || textLength > maxEventText) {
                ++dropped_;
                return false;
            }
            try {
                events_.push_back({nextSequence_, event});
                ++nextSequence_;
                return true;
            } catch (...) {
                ++dropped_;
                return false;
            }
        }

        std::string id_;
        std::size_t capacity_;
        std::optional<Request> request_;
        std::vector<Observation> events_;
        std::uint64_t generation_{};
        std::size_t registrationCount_{};
        std::uint64_t dropped_{};
        std::uint64_t nextSequence_{1};
        bool loaded_{};
        bool pending_{};
    };

    // Protect lifecycle metadata and the bounded owned event buffer.
    // A report task obtains its own copy and serializes it outside this mutex.
    // In-flight file selection and repeated post-load notifications fail
    // closed until the next pre-load establishes a fresh choice.
    class Lifecycle
    {
    public:
        struct Load
        {
            bool suppressMcm;
            std::optional<std::uint64_t> generation;
        };

        explicit Lifecycle(std::string id) : session_(std::move(id)) {}

        std::uint64_t BeginLoad()
        {
            std::lock_guard lock(mutex_);
            suppressMcm_ = true;
            readThread_ = 0;
            return session_.PreLoad(std::nullopt);
        }

        bool SelectRequest(std::uint64_t generation, bool present, std::optional<Request> request)
        {
            std::lock_guard lock(mutex_);
            const bool passive = present || request.has_value();
            if (!session_.CanSelectRequest(generation)) return false;
            if (request && (consumedRequests_.size() >= maxConsumedRequests ||
                            !consumedRequests_.insert(request->id).second)) {
                request.reset();
            }
            if (!session_.SelectRequest(generation, std::move(request))) return false;
            suppressMcm_ = passive;
            return true;
        }

        Load FinishLoad(bool success, std::uint32_t thread = 0, std::span<const Event> descriptors = {})
        {
            std::lock_guard lock(mutex_);
            const bool selected = session_.PostLoad(success);
            if (selected) readThread_ = success ? thread : 0;
            if (selected && success) {
                for (const auto& row : descriptors) session_.Publish(session_.Generation(), row);
            }
            return {suppressMcm_, selected ? std::optional{session_.Generation()} : std::nullopt};
        }

        bool CanRead(std::uint64_t generation, std::uint32_t thread) const
        {
            std::lock_guard lock(mutex_);
            return session_.Generation() == generation && session_.Loaded() &&
                readThread_ != 0 && readThread_ == thread;
        }

        bool SuppressMcm() const
        {
            std::lock_guard lock(mutex_);
            return suppressMcm_;
        }

        bool IsCurrent(std::uint64_t generation) const
        {
            std::lock_guard lock(mutex_);
            return session_.Generation() == generation && !session_.CanSelectRequest(generation) &&
                session_.CurrentRequest().has_value();
        }

        std::optional<Session> Snapshot(std::uint64_t generation) const
        {
            std::lock_guard lock(mutex_);
            if (session_.Generation() != generation || session_.CanSelectRequest(generation) ||
                !session_.CurrentRequest()) return std::nullopt;
            return session_;
        }

        std::optional<Invocation> BeginInvocation() const
        {
            std::lock_guard lock(mutex_);
            return session_.BeginInvocation();
        }

        bool PublishInvocation(const Invocation& invocation, Event event)
        {
            std::lock_guard lock(mutex_);
            return session_.PublishInvocation(invocation, std::move(event));
        }

        bool DropInvocation(const Invocation& invocation)
        {
            std::lock_guard lock(mutex_);
            return session_.DropInvocation(invocation);
        }

    private:
        mutable std::mutex mutex_;
        Session session_;
        std::set<std::string> consumedRequests_;
        std::uint32_t readThread_{};
        bool suppressMcm_{};
    };

    inline std::string_view Name(Kind kind)
    {
        switch (kind) {
        case Kind::registration_change: return "registration_change";
        case Kind::recipient: return "recipient";
        case Kind::control_map: return "control_map";
        case Kind::native_descriptor: return "native_descriptor";
        case Kind::registration_snapshot: return "registration_snapshot";
        case Kind::input_query: return "input_query";
        case Kind::native_listener: return "native_listener";
        }
        return "unknown";
    }

    inline std::string_view Name(Operation operation)
    {
        switch (operation) {
        case Operation::register_key: return "register_key";
        case Operation::unregister_key: return "unregister_key";
        case Operation::unregister_all_keys: return "unregister_all_keys";
        case Operation::register_control: return "register_control";
        case Operation::unregister_control: return "unregister_control";
        case Operation::unregister_all_controls: return "unregister_all_controls";
        case Operation::resolve: return "resolve";
        case Operation::mapping: return "mapping";
        case Operation::descriptor: return "descriptor";
        case Operation::subscription: return "subscription";
        case Operation::query: return "query";
        case Operation::listener: return "listener";
        }
        return "unknown";
    }

    inline void Handle(std::ostream& out, const std::optional<std::uint64_t>& value)
    {
        if (value) {
            out << '"' << std::hex << std::setw(16) << std::setfill('0') << *value << std::dec << '"';
        } else {
            out << "null";
        }
    }

    template<class T>
    inline void Number(std::ostream& out, const std::optional<T>& value)
    {
        if (value) {
            out << *value;
        } else {
            out << "null";
        }
    }

    inline void Boolean(std::ostream& out, const std::optional<bool>& value)
    {
        out << (value ? (*value ? "true" : "false") : "null");
    }

    inline void WriteJson(std::ostream& out, const Session& session, std::string_view runtime,
                          std::string_view skseVersion, const std::vector<Capability>& capabilities)
    {
        const auto& request = session.CurrentRequest();
        if (!request) {
            return;
        }
        bool complete = session.Loaded() && session.Dropped() == 0 && !capabilities.empty();
        for (const auto& capability : capabilities) {
            complete = complete && capability.status == "observed";
        }
        out << "{\n  \"schema\": \"KBM-PASSIVE1\",\n  \"session_id\": ";
        McmCapture::String(out, session.Id());
        out << ",\n  \"load_generation\": " << session.Generation() << ",\n  \"request_id\": ";
        McmCapture::String(out, request->id);
        out << ",\n  \"profile_fingerprint\": "; McmCapture::String(out, request->profile);
        out << ",\n  \"load_order_sha256\": "; McmCapture::String(out, request->loadOrder);
        out << ",\n  \"source_fingerprint\": "; McmCapture::String(out, request->source);
        out << ",\n  \"expected_save\": {\"save_name\": "; McmCapture::String(out, request->save);
        out << ", \"ess_sha256\": "; McmCapture::String(out, request->essDigest);
        out << ", \"cosave_sha256\": "; McmCapture::String(out, request->cosaveDigest);
        out << ", \"identity_verified\": false},\n  \"runtime\": "; McmCapture::String(out, runtime);
        out << ",\n  \"skse_version\": "; McmCapture::String(out, skseVersion);
        out << ",\n  \"plugin_version\": \"0.3.3\",\n  \"loaded\": " << (session.Loaded() ? "true" : "false");
        out << ",\n  \"complete\": " << (complete ? "true" : "false");
        out << ",\n  \"dropped_events\": " << session.Dropped() << ",\n  \"capabilities\": [";
        bool first = true;
        for (const auto& capability : capabilities) {
            if (!first) out << ',';
            first = false;
            out << "\n    {\"name\": "; McmCapture::String(out, capability.name);
            out << ", \"status\": "; McmCapture::String(out, capability.status);
            out << ", \"detail\": "; McmCapture::String(out, capability.detail);
            out << '}';
        }
        out << "\n  ],\n  \"events\": [";
        first = true;
        for (const auto& row : session.Events()) {
            const auto& event = row.event;
            if (!first) out << ',';
            first = false;
            out << "\n    {\"seq\": " << row.seq << ", \"kind\": "; McmCapture::String(out, Name(event.kind));
            out << ", \"operation\": "; McmCapture::String(out, Name(event.operation));
            out << ", \"saved_handle\": "; Handle(out, event.savedHandle);
            out << ", \"receiver_handle\": "; Handle(out, event.receiver);
            out << ", \"receiver_present\": "; Boolean(out, event.receiverPresent);
            out << ", \"receiver_form_id\": "; Number(out, event.receiverFormId);
            out << ", \"receiver_alias_id\": "; Number(out, event.receiverAliasId);
            out << ", \"during_load\": "; Boolean(out, event.duringLoad);
            out << ", \"attached_script\": "; McmCapture::NullableString(out, event.attachedScript);
            out << ", \"caller_script\": "; McmCapture::NullableString(out, event.callerScript);
            out << ", \"caller_function\": "; McmCapture::NullableString(out, event.callerFunction);
            out << ", \"raw_key\": "; Number(out, event.rawKey);
            out << ", \"control\": "; McmCapture::NullableString(out, event.control);
            out << ", \"context\": "; Number(out, event.context);
            out << ", \"device\": "; Number(out, event.device);
            out << ", \"raw_modifier\": "; Number(out, event.rawModifier);
            out << ", \"index_in_context\": "; Number(out, event.indexInContext);
            out << ", \"remappable\": "; Boolean(out, event.remappable);
            out << ", \"linked\": "; Boolean(out, event.linked);
            out << ", \"group_flags\": "; Number(out, event.groupFlags);
            out << ", \"declaring_script\": "; McmCapture::NullableString(out, event.declaringScript);
            out << ", \"function\": "; McmCapture::NullableString(out, event.function);
            out << ", \"native\": "; Boolean(out, event.native);
            out << ", \"is_static\": "; Boolean(out, event.isStatic);
            out << ", \"parameter_count\": "; Number(out, event.parameterCount);
            out << ", \"parameter_type\": "; Number(out, event.parameterType);
            out << ", \"return_type\": "; Number(out, event.returnType);
            out << ", \"query_device\": "; Number(out, event.queryDevice);
            out << ", \"native_module\": "; McmCapture::NullableString(out, event.nativeModule);
            out << ", \"listener_index\": "; Number(out, event.listenerIndex);
            out << ", \"detail\": "; McmCapture::NullableString(out, event.detail);
            out << '}';
        }
        out << "\n  ]\n}\n";
    }
}
