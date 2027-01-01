"""Verify post-cutover live check assertions without opening installed MO2."""

import unittest
from types import SimpleNamespace
from unittest.mock import patch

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
