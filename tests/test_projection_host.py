"""Desktop requests may address only the current projection's trusted objects."""

import json
import unittest
from dataclasses import replace

from keybind_manager import view
from keybind_manager.model import ScanResult, SetIn
from keybind_manager.projection_host import HostProjection, HostRequestError, HostStamp

from .helpers import bind


class TestHostProjection(unittest.TestCase):
    def setUp(self):
        self.stamp = HostStamp("session-a", "Profile A", "save-revision-a", 12)
        first = bind(7, 34, mod="First")
        self.first = replace(
            first,
            layers=(
                replace(
                    first.source,
                    real_path="/example/old.ini",
                    setting="old setting",
                ),
                replace(first.source, set_in=SetIn.SAVE, raw_value="private saved value"),
            ),
        )
        self.second = bind(19, 35, mod="Second")
        self.result = ScanResult([self.first, self.second], [], {})
        self.host = HostProjection(self.stamp, self.result)
        self.handles = self.host.handles()

    def request(self, row=7, operation="inspect", **changes):
        return {
            "session": "session-a",
            "profile": "Profile A",
            "saveRevision": "save-revision-a",
            "generation": 12,
            "requestId": "request-1",
            "operation": operation,
            "rowHandle": self.handles[row]["rowHandle"],
            **changes,
        }

    def test_inspect_resolves_current_authoritative_row(self):
        request = self.request()
        resolved = self.host.resolve(request)

        self.assertIs(resolved.row, self.first)
        self.assertIsNone(resolved.source)
        self.assertEqual(resolved.stamp, self.stamp)
        self.assertEqual(resolved.operation, "inspect")
        self.assertEqual(resolved.request_id, "request-1")
        self.assertTrue(self.host.accepts(resolved))
        self.assertEqual(
            set(self.host.capabilities),
            {"inspect", "openSource", "copyPath", "showFolder", "setContext"},
        )

    def test_open_source_resolves_only_the_requested_winner_or_layer(self):
        handles = self.handles[7]["sourceHandles"]
        for slot, source in [(0, self.first.source), (1, self.first.layers[0])]:
            with self.subTest(slot=slot):
                resolved = self.host.resolve(
                    self.request(operation="openSource", sourceHandle=handles[slot]["sourceHandle"])
                )
                self.assertIs(resolved.row, self.first)
                self.assertIs(resolved.source, source)
                self.assertEqual(resolved.operation, "openSource")
                self.assertTrue(self.host.accepts(resolved))

    def test_handle_catalog_excludes_hidden_rows_and_private_source_details(self):
        hidden_context = replace(bind(23, 36), context="Hidden context")
        full = ScanResult([self.first, self.second, hidden_context], [], {})
        visible = view.visible(full, {"Hidden context"}, {"Second"})
        handles = HostProjection(self.stamp, visible).handles()

        self.assertEqual(set(handles), {7})
        self.assertTrue(isinstance(handles[7]["rowHandle"], str))
        self.assertNotEqual(handles[7]["rowHandle"], "7")
        self.assertEqual(
            [source["canOpen"] for source in handles[7]["sourceHandles"]],
            [True, True, False],
        )
        serialized = json.dumps(handles)
        for secret in (
            self.first.source.real_path,
            self.first.source.setting,
            self.first.layers[0].real_path,
            self.first.layers[0].setting,
            self.first.layers[1].raw_value,
            "Hidden context",
            "Profile A",
            "Second",
        ):
            self.assertNotIn(secret, serialized)

    def test_hidden_row_handle_is_rejected(self):
        visible = view.visible(self.result, set(), {"Second"})
        host = HostProjection(self.stamp, visible)
        with self.assertRaises(HostRequestError):
            host.resolve(self.request(row=19))

    def test_wrong_session_profile_save_or_generation_is_rejected(self):
        for change in (
            {"session": "different-session"},
            {"profile": "Different profile"},
            {"saveRevision": ""},
            {"saveRevision": "different-revision"},
            {"generation": 11},
            {"generation": 13},
            {"generation": True},
            {"generation": 12.0},
        ):
            with self.subTest(change=change):
                with self.assertRaises(HostRequestError):
                    self.host.resolve(self.request(**change))

    def test_malformed_or_unrecognized_requests_are_rejected(self):
        cases = [
            None,
            [],
            "inspect",
            self.request(requestId=""),
            self.request(requestId="   "),
            self.request(requestId=1),
            self.request(rowHandle=7),
            self.request(operation="delete"),
            self.request(operation=[]),
            self.request(path="/example/arbitrary.ini"),
            self.request(sourceHandle=self.handles[7]["sourceHandles"][0]["sourceHandle"]),
            self.request(operation="openSource"),
            self.request(operation="openSource", sourceHandle=[]),
        ]
        for key in self.request():
            missing_field = self.request()
            del missing_field[key]
            cases.append(missing_field)
        for malformed in cases:
            with self.subTest(malformed=malformed):
                with self.assertRaises(HostRequestError):
                    self.host.resolve(malformed)

    def test_wrong_row_or_source_handles_are_rejected(self):
        bad_requests = (
            self.request(rowHandle="7"),
            self.request(operation="openSource", sourceHandle="unknown token"),
            self.request(
                operation="openSource",
                sourceHandle=self.handles[19]["sourceHandles"][0]["sourceHandle"],
            ),
            self.request(operation="openSource", sourceHandle=self.handles[7]["rowHandle"]),
        )
        for request in bad_requests:
            with self.subTest(request=request):
                with self.assertRaises(HostRequestError):
                    self.host.resolve(request)

    def test_native_open_is_denied_for_non_openable_source(self):
        for source in (
            self.first.layers[1],
            replace(self.first.source, real_path=""),
            replace(self.first.source, set_in=SetIn.PLUGIN_DEFAULT),
            replace(self.first.source, set_in=SetIn.SCRIPT_DECLARATION),
        ):
            with self.subTest(set_in=source.set_in, real_path=source.real_path):
                row = replace(self.first, source=source)
                host = HostProjection(self.stamp, ScanResult([row], [], {}))
                handles = host.handles()[7]
                self.assertFalse(handles["sourceHandles"][0]["canOpen"])
                request = self.request(
                    operation="openSource",
                    rowHandle=handles["rowHandle"],
                    sourceHandle=handles["sourceHandles"][0]["sourceHandle"],
                )
                with self.assertRaises(HostRequestError):
                    host.resolve(request)

    def test_other_projection_cannot_accept_old_handles_or_resolved_requests(self):
        old_request = self.request()
        old_result = self.host.resolve(old_request)

        for stamp in (self.stamp, replace(self.stamp, generation=13)):
            with self.subTest(stamp=stamp):
                host = HostProjection(stamp, self.result)
                self.assertNotEqual(host.handles()[7]["rowHandle"], self.handles[7]["rowHandle"])
                with self.assertRaises(HostRequestError):
                    host.resolve(old_request)
                self.assertFalse(host.accepts(old_result))

    def test_close_invalidates_in_flight_request_and_all_handles(self):
        request = self.request()
        pending = self.host.resolve(request)
        self.host.close()

        self.assertEqual(self.host.handles(), {})
        self.assertEqual(self.host.capabilities, ())
        self.assertFalse(self.host.accepts(pending))
        with self.assertRaises(HostRequestError):
            self.host.resolve(request)

    def test_returned_handle_catalog_cannot_modify_trusted_mapping(self):
        request = self.request()
        self.handles[7]["rowHandle"] = "modified"
        self.handles[7]["sourceHandles"].clear()

        self.assertIs(self.host.resolve(request).row, self.first)
        self.assertEqual(len(self.host.handles()[7]["sourceHandles"]), 3)

    def test_constructor_rejects_duplicate_visible_ids(self):
        duplicate = replace(self.second, id=7)
        with self.assertRaises(ValueError):
            HostProjection(self.stamp, ScanResult([self.first, duplicate], [], {}))

    def test_stamp_rejects_invalid_identity(self):
        for values in (
            ("", "Profile A", "", 0),
            ("session-a", "", "", 0),
            ("session-a", "Profile A", None, 0),
            ("session-a", "Profile A", "", -1),
            ("session-a", "Profile A", "", True),
            ("session-a", "Profile A", "", 2**53),
        ):
            with self.subTest(values=values):
                with self.assertRaises(ValueError):
                    HostStamp(*values)

    def test_profile_only_stamp_uses_empty_save_revision(self):
        stamp = replace(self.stamp, save_revision="")
        host = HostProjection(stamp, self.result)
        request = self.request(saveRevision="", rowHandle=host.handles()[7]["rowHandle"])
        self.assertEqual(host.resolve(request).stamp.save_revision, "")
        self.assertEqual(
            stamp.wire(),
            {"session": "session-a", "profile": "Profile A", "saveRevision": "", "generation": 12},
        )

    def test_stamp_accepts_largest_exact_javascript_integer(self):
        upper = HostStamp("session-a", "Profile A", "", 2**53 - 1)
        self.assertEqual(upper.wire()["generation"], 2**53 - 1)


if __name__ == "__main__":
    unittest.main()
