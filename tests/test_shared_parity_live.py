"""Verify post-cutover live check assertions without opening installed MO2."""

import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from tools import kbm_shared_live as live


class TestSharedParityEvidence(unittest.TestCase):
    def test_group_membership_compares_numeric_identity_and_members(self):
        self.assertTrue(hasattr(live, "group_membership"))
        groups = [
            {"identity": ["key", 2], "rowIds": [3, 1]},
            {"identity": ["mod", "2"], "rowIds": [2]},
        ]
        reversed_members = [groups[1], {**groups[0], "rowIds": [1, 3]}]
        self.assertEqual(live.group_membership(groups), live.group_membership(reversed_members))
        self.assertNotEqual(live.group_membership(groups), live.group_membership(groups[:1]))
        # Qt's JS bridge may return an integral JSON number as a Python float.
        qt_members = [groups[1], {"identity": ["key", 2.0], "rowIds": [1.0, 3.0]}]
        self.assertEqual(live.group_membership(groups), live.group_membership(qt_members))
        with self.assertRaisesRegex(RuntimeError, "Duplicate group identity"):
            live.group_membership([groups[0], qt_members[1]])

    def test_shared_only_assertion_rejects_leftover_classic_widgets(self):
        self.assertTrue(hasattr(live, "check_shared_only"))
        window = SimpleNamespace(web=object())
        live.check_shared_only(window)
        window.tree = object()
        with self.assertRaisesRegex(RuntimeError, "tree"):
            live.check_shared_only(window)

    def test_retirement_requires_absent_module_and_setting(self):
        with patch.object(live, "registered_tool") as tool:
            tool.return_value.settings.return_value = [SimpleNamespace(key="editor_command")]
            with patch("importlib.util.find_spec", return_value=None):
                live.confirm_classic_retired()
                tool.return_value.settings.return_value.append(SimpleNamespace(key="legacy_dialog"))
                with self.assertRaisesRegex(RuntimeError, "selectable"):
                    live.confirm_classic_retired()
            with patch("importlib.util.find_spec", return_value=object()):
                with self.assertRaisesRegex(RuntimeError, "still installed"):
                    live.confirm_classic_retired()

    def test_reset_does_not_toggle_group_menu_when_group_already_matches(self):
        page = object()
        with (
            patch.object(live, "click") as click,
            patch.object(live, "javascript", return_value=True),
        ):
            live.reset(page)
        click.assert_called_once_with(page, "#reset")

    def test_recovered_renderer_waits_for_actual_page_bootstrap_before_reset(self):
        previous_result = SimpleNamespace(binds=[1])
        previous = SimpleNamespace()
        window = SimpleNamespace(
            web=previous,
            result=previous_result,
            _session="old",
            _web_unavailable=False,
            _scan_active=False,
            _recovery_page=object(),
        )
        window._pages = SimpleNamespace(currentWidget=lambda: window._recovery_page)

        def fail(_message):
            window.web = None
            window._web_unavailable = True

        def retry():
            window.web = SimpleNamespace(_ready=False)
            window.result = SimpleNamespace(binds=[1])
            window._session = "new"

        previous._failure = fail
        window.retry_btn = SimpleNamespace(
            isVisible=lambda: True, isEnabled=lambda: True, click=retry
        )

        def page_ready(current):
            current.web._ready = True

        def scan(current):
            self.assertTrue(current.web._ready)
            return 1

        with (
            patch.object(
                live, "wait", side_effect=lambda predicate, *_args: self.assertTrue(predicate())
            ),
            patch.object(live, "wait_page_ready", side_effect=page_ready),
            patch.object(live, "check_scan", side_effect=scan),
        ):
            live.check_renderer_recovery(window)

    def test_publication_wait_handles_late_message_and_stops_timer(self):
        window = SimpleNamespace(web=SimpleNamespace(page=object()))
        for title in ("Viewer snapshot published", "Cannot publish viewer snapshot"):
            with (
                self.subTest(title=title),
                patch("PyQt6.QtCore.QTimer") as timer_class,
                patch.object(live, "action"),
                patch.object(
                    live, "take_publication_message", side_effect=[None, (title, "Details")]
                ),
                patch.object(live, "wait") as wait,
            ):
                timer = timer_class.return_value

                def poll(predicate, *_args):
                    callback = timer.timeout.connect.call_args.args[0]
                    callback()
                    self.assertFalse(predicate())
                    callback()
                    self.assertTrue(predicate())

                wait.side_effect = poll
                if title == "Viewer snapshot published":
                    live.wait_for_publication(window, lambda: True)
                else:
                    with self.assertRaisesRegex(RuntimeError, "Cannot publish viewer snapshot"):
                        live.wait_for_publication(window, lambda: False)
                timer.start.assert_called_once_with(100)
                timer.stop.assert_called_once_with()

    def test_publication_message_ignores_unowned_and_unrelated_dialogs(self):
        owner = object()

        class Message:
            def __init__(self, parent, title):
                self.parent = Mock(return_value=parent)
                self.windowTitle = Mock(return_value=title)
                self.text = Mock(return_value="Details")
                self.isVisible = Mock(return_value=True)
                self.accept = Mock()

        unowned = Message(object(), "Viewer snapshot published")
        unrelated = Message(owner, "Other message")
        failure = Message(owner, "Save changed")
        with (
            patch("PyQt6.QtWidgets.QMessageBox", Message),
            patch(
                "PyQt6.QtWidgets.QApplication.topLevelWidgets",
                return_value=[unowned, unrelated, failure],
            ),
        ):
            self.assertEqual(live.take_publication_message(owner), ("Save changed", "Details"))
        unowned.accept.assert_not_called()
        unrelated.accept.assert_not_called()
        failure.accept.assert_called_once_with()
