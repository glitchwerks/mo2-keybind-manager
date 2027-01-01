"""Test utilities shared by native dialogs without importing the classic viewer."""

import os
import time

from .helpers import FIXTURES

GOLDEN = os.path.join(FIXTURES, "golden")


class MemoryStore:
    def __init__(self, data=None):
        self.data = dict(data or {})

    def get(self, key, default=None):
        return self.data.get(key, default)

    def set(self, key, value):
        self.data[key] = value


def wait_for(condition, description, timeout=5):
    """Process Qt signals while waiting for asynchronous native operations."""
    from PyQt6.QtTest import QTest

    deadline = time.monotonic() + timeout
    while not condition():
        if time.monotonic() >= deadline:
            raise AssertionError(f"Timed out waiting for {description}")
        QTest.qWait(10)


def click(widget):
    """Send a real mouse click to an available native control."""
    from PyQt6.QtCore import Qt
    from PyQt6.QtTest import QTest

    if not widget.isVisible() or not widget.isEnabled():
        raise AssertionError(f"Cannot click hidden or disabled control: {widget!r}")
    QTest.mouseClick(widget, Qt.MouseButton.LeftButton)
