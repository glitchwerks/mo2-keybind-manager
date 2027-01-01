"""Test local viewer packaging and the asynchronous desktop transport."""

import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

try:
    from PyQt6.QtWebChannel import QWebChannel  # noqa: F401
    from PyQt6.QtWidgets import QApplication
except ImportError:
    Bridge = None
else:
    from keybind_manager.projection_host import HostRequestError
    from keybind_manager.ui.web_host import Bridge, WebHost, prepare_page


@unittest.skipIf(Bridge is None, "PyQt6 unavailable")
class WebHostTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.dispatch = Mock(return_value=None)
        self.bridge = Bridge(self.dispatch)
        self.answers = []
        self.publications = []
        self.bridge.replied.connect(lambda text: self.answers.append(json.loads(text)))
        self.bridge.published.connect(lambda text: self.publications.append(json.loads(text)))

    def test_accepted_requests_resolve_once(self):
        self.bridge.ready()
        self.dispatch.return_value = {"ok": True}
        request = {"operation": "bootstrap", "requestId": "1"}
        self.bridge.dispatch(json.dumps(request))
        self.dispatch.assert_not_called()
        self.app.processEvents()
        self.dispatch.assert_called_once_with(request)
        self.assertEqual(self.answers, [{"requestId": "1", "result": {"ok": True}, "error": ""}])
        self.bridge.reply("1", {"late": True})
        self.assertEqual(len(self.answers), 1)

    def test_async_requests_ignore_duplicate_pending_ids_and_late_reply(self):
        self.bridge.ready()
        request = {"operation": "rescan", "requestId": "2"}
        self.bridge.dispatch(json.dumps(request))
        self.bridge.dispatch(json.dumps(request))
        self.app.processEvents()
        self.dispatch.assert_called_once_with(request)
        self.bridge.reply("2", error="Scan failed")
        self.assertEqual(self.answers, [{"requestId": "2", "result": None, "error": "Scan failed"}])
        self.bridge.reply("2", {"late": True})
        self.assertEqual(len(self.answers), 1)

    def test_malformed_messages_and_closed_bridge(self):
        self.bridge.dispatch('{"requestId":"1"}')
        self.dispatch.assert_not_called()
        self.bridge.ready()
        for invalid in ("[]", "{", '{"requestId":[]}', '{"requestId":" "}', '"foo"'):
            self.bridge.dispatch(invalid)
        self.dispatch.assert_not_called()
        self.bridge.dispatch('{"requestId":"p"}')
        self.app.processEvents()
        self.bridge.shutdown()
        self.bridge.reply("p", {"late": True})
        self.bridge.dispatch('{"requestId":"2"}')
        self.assertEqual(self.answers, [])
        self.assertEqual(self.dispatch.call_count, 1)

    def test_publication_waits_for_ready_and_keeps_latest(self):
        self.bridge.publish({"generation": 1})
        self.bridge.publish({"generation": 2})
        self.assertEqual(self.publications, [])
        self.bridge.ready()
        self.bridge.ready()
        self.assertEqual(self.publications, [{"generation": 2}])
        self.bridge.publish({"generation": 3})
        self.bridge.shutdown()
        self.bridge.publish({"generation": 4})
        self.assertEqual(self.publications, [{"generation": 2}, {"generation": 3}])

    def test_dispatch_errors_cannot_escape_event_loop(self):
        self.bridge.ready()
        self.dispatch.side_effect = RuntimeError("native exception")
        with (
            patch("keybind_manager.ui.web_diagnostics.record_exception") as diagnostic,
            self.assertLogs("keybind_manager.ui.web_host", "ERROR"),
        ):
            self.bridge.dispatch('{"requestId":"1"}')
            self.app.processEvents()
        self.assertEqual(diagnostic.call_args.args[0], "bridge.request_failed")
        self.assertEqual(set(diagnostic.call_args.kwargs), {"host"})
        self.assertEqual(
            self.answers, [{"requestId": "1", "result": None, "error": "Desktop action failed."}]
        )

    def test_close_cancels_queued_native_dispatch(self):
        self.bridge.ready()
        self.bridge.dispatch('{"requestId":"1"}')
        self.bridge.shutdown()
        self.app.processEvents()
        self.dispatch.assert_not_called()
        self.assertEqual(self.answers, [])

    def test_validation_error_preserves_safe_message(self):
        self.bridge.ready()
        self.dispatch.side_effect = HostRequestError("Profile changed.")
        self.bridge.dispatch('{"requestId":"1"}')
        self.app.processEvents()
        self.assertEqual(
            self.answers, [{"requestId": "1", "result": None, "error": "Profile changed."}]
        )

    def test_stages_matching_shared_assets_and_an_allowlisted_local_entry(self):
        assets = Path(__file__).resolve().parents[1] / "keybind_manager" / "assets"
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory)
            files = prepare_page(assets, target)
            self.assertEqual(
                set(files),
                {
                    path.relative_to(target).as_posix()
                    for path in target.rglob("*")
                    if path.is_file()
                },
            )
            for name in files:
                if name != "index.html":
                    source = (
                        assets / name if name.startswith("fonts/") else assets / "viewer" / name
                    )
                    self.assertEqual(source.read_bytes(), (target / name).read_bytes())
            entry = (target / "index.html").read_text(encoding="utf-8")
            self.assertIn("default-src 'none'", entry)
            self.assertIn("connect-src 'none'", entry)
            self.assertIn("qrc:///qtwebchannel/qwebchannel.js", entry)
            self.assertIn("mo2-adapter.js", entry)
            self.assertIn("unified.js", entry)

    def test_renderer_lifecycle_records_pid_and_termination_status(self):
        host = SimpleNamespace(_diagnostic_id="host-test", _renderer_pid=0, _failure=Mock())
        status = SimpleNamespace(name="CrashedTerminationStatus")
        with patch("keybind_manager.ui.web_diagnostics.record") as diagnostic:
            WebHost._pid_changed(host, 1234)
            WebHost._loaded(host, True)
            WebHost._terminated(host, status, 7)
        self.assertEqual(host._renderer_pid, 1234)
        self.assertEqual(
            [call.args[0] for call in diagnostic.call_args_list],
            [
                "webhost.renderer_pid_changed",
                "webhost.load_finished",
                "webhost.renderer_terminated",
            ],
        )
        self.assertEqual(
            diagnostic.call_args.kwargs,
            {
                "host": "host-test",
                "renderer_pid": 1234,
                "status": "CrashedTerminationStatus",
                "code": 7,
            },
        )
        host._failure.assert_called_once_with("Shared viewer renderer exited (7).")

    def test_shutdown_records_completion_and_keeps_existing_idempotence(self):
        host = SimpleNamespace(
            _diagnostic_id="host-test",
            _renderer_pid=1234,
            _closed=False,
            _failed=False,
            _timeout=Mock(),
            bridge=Mock(),
            view=Mock(),
            page=Mock(),
        )
        with patch("keybind_manager.ui.web_diagnostics.record") as diagnostic:
            WebHost.shutdown(host)
            WebHost.shutdown(host)
        self.assertTrue(host._closed)
        self.assertEqual(
            [call.args[0] for call in diagnostic.call_args_list],
            ["webhost.shutting_down", "webhost.shutdown_complete"],
        )
        host.view.stop.assert_called_once_with()
        host.page.setWebChannel.assert_called_once_with(None)

    def test_failed_renderer_shutdown_is_deferred_once(self):
        host = SimpleNamespace(
            _diagnostic_id="host-test",
            _renderer_pid=1234,
            _closed=False,
            _failed=True,
            _timeout=Mock(),
            bridge=Mock(),
            view=Mock(),
            page=Mock(),
            hide=Mock(),
            setParent=Mock(),
        )
        retained = []
        with (
            patch("keybind_manager.ui.web_host._FAILED_HOSTS", retained),
            patch("keybind_manager.ui.web_diagnostics.record") as diagnostic,
        ):
            WebHost.shutdown(host)
            WebHost.shutdown(host)
        self.assertTrue(host._closed)
        self.assertEqual(len(retained), 1)
        self.assertIs(retained[0], host)
        host._timeout.stop.assert_called_once_with()
        host.bridge.shutdown.assert_called_once_with()
        host.hide.assert_called_once_with()
        host.setParent.assert_called_once_with(None)
        host.view.stop.assert_not_called()
        host.page.setWebChannel.assert_not_called()
        self.assertEqual(
            [call.args[0] for call in diagnostic.call_args_list],
            ["webhost.shutting_down", "webhost.shutdown_deferred"],
        )
