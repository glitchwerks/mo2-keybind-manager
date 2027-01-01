"""Opt-in installed-host verification of the production shared MO2 tool."""

from __future__ import annotations

import json
import logging
import os
import time
from pathlib import Path
from types import SimpleNamespace


class OverlayStore:
    """Exercise real preference migration and reopen without writing user choices."""

    def __init__(self, original):
        self.original = original
        self.values = {}

    def get(self, name, default=None):
        return self.values.get(name, self.original.get(name, default))

    def set(self, name, value):
        self.values[name] = value


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def wait(predicate, message, timeout=180):
    from PyQt6.QtWidgets import QApplication

    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        QApplication.processEvents()
        if predicate():
            return
        time.sleep(0.02)
    raise RuntimeError(message)


def javascript(page, script):
    result = []
    page.runJavaScript(script, result.append)
    wait(lambda: bool(result), "WebEngine script timed out", 15)
    return result[0]


def click(page, selector):
    wait(
        lambda: javascript(
            page,
            f"""(() => {{
      const target = document.querySelector({json.dumps(selector)});
      if (!target || target.disabled || !target.getClientRects().length) return false;
      target.click(); return true;
    }})()""",
        ),
        f"Missing enabled shared control: {selector}",
        15,
    )


def action(page, name):
    controls = {
        "selectSave": "#saveBrowse",
        "setAssumedDefaults": "#includeAssumed",
        "setVisibility": "#visibility",
    }
    if name in controls:
        click(page, controls[name])
        return
    selector = f'[data-action="{name}"]'
    if not javascript(
        page, f"Boolean(document.querySelector({json.dumps(selector)})?.getClientRects().length)"
    ):
        click(page, "#toolsButton")
    click(page, selector)


def rows(page):
    return set(
        javascript(
            page,
            "Array.from(document.querySelectorAll('#rows [data-row]'), r=>Number(r.dataset.row))",
        )
        or []
    )


def reset(page):
    click(page, "#reset")
    click(page, "#groupButton")
    click(page, '[data-group="None"]')


def open_tool(parent):
    import gc

    from PyQt6.QtGui import QAction

    from keybind_manager.plugin_tools import KeybindManagerTool
    from keybind_manager.ui import dialog
    from keybind_manager.ui.shared_dialog import SharedKeybindDialog

    actions = [
        a
        for a in parent.findChildren(QAction)
        if a.text().replace("&", "").strip() == "Keybind Manager" and a.isEnabled()
    ]
    instances = [
        obj
        for obj in gc.get_objects()
        if type(obj) is KeybindManagerTool and obj._organizer is not None
    ]
    require(len(instances) == 1, "The registered Keybind Manager tool was not uniquely found")
    tool = instances[0]
    require(
        tool._shared_runtime is not None,
        "Shared runtime unavailable: " + (tool._shared_runtime_error or "Support not configured"),
    )
    if actions:
        actions[0].trigger()
    else:
        # Some MO2 builds populate the Tools menu on demand. Invoke the display
        # method of the already registered Python tool, without creating a
        # second tool or reinitializing the renderer after startup.
        tool.display()
    wait(lambda: dialog._SHOWN.get("dialog") is not None, "Tool window did not open", 15)
    window = dialog._SHOWN["dialog"]
    require(
        isinstance(window, SharedKeybindDialog),
        "Installed tool fell back to the legacy dialog: "
        + (tool._shared_runtime_error or "Legacy route selected"),
    )
    wait(
        lambda: window.result is not None and not window._scan_active,
        "Initial shared scan did not finish",
    )
    wait(
        lambda: javascript(
            window.web.page,
            "document.documentElement.dataset.host === 'mo2' && document.querySelector('#profile').textContent !== 'No snapshot available'",
        ),
        "Shared page did not receive live rows",
        30,
    )
    return window


def check_scan(window):
    page = window.web.page
    reset(page)
    expected = {b.id for b in window.result.binds}
    wait(lambda: rows(page) == expected, "Shared table does not match the visible Python scan", 20)
    return len(expected)


def check_tools(window):
    """Check the installed shared and retained native Tools menus."""
    page = window.web.page
    click(page, "#toolsButton")
    require(
        javascript(
            page,
            "Boolean(document.querySelector('#toolsMenu [data-action=publish]')?.getClientRects().length) "
            "&& !document.querySelector('[data-action=openBrowser], [data-action=exportHtml]')",
        ),
        "Shared Tools still offers external browser actions or lacks publication",
    )
    click(page, "#toolsButton")
    native_actions = window.tools_button.menu().actions()
    require(
        window.publish_viewer_button in native_actions
        and all("browser" not in action.text().casefold() for action in native_actions),
        "Native Tools still offers external browser actions or lacks publication",
    )
    capabilities = window._capabilities()
    require(
        capabilities.get("publish") is True
        and "openBrowser" not in capabilities
        and "exportHtml" not in capabilities,
        "Native host still advertises an external browser operation",
    )


def publication_id(path):
    try:
        data = json.loads(path.read_bytes())
    except (OSError, ValueError):
        return None
    return data.get("publicationId") if isinstance(data, dict) else None


def check_native_hover(parent):
    """Exercise the legacy summary control in the installed MO2 Qt version."""
    from PyQt6.QtGui import QImage, QPainter
    from PyQt6.QtWidgets import (
        QApplication,
        QDialog,
        QPushButton,
        QStyle,
        QStyleOptionButton,
        QVBoxLayout,
    )

    from keybind_manager.ui import theme

    sample = QDialog(parent)
    sample.setStyleSheet(theme.stylesheet())
    layout = QVBoxLayout(sample)
    pill = QPushButton("5 conflicts · 10 binds", sample)
    pill.setObjectName("pill")
    pill.setProperty("tone", "conflict")
    pill.setCheckable(True)
    pill.setMinimumWidth(200)
    layout.addWidget(pill)
    sample.show()
    QApplication.processEvents()

    def luminance(rgb):
        def linear(channel):
            value = channel / 255
            return value / 12.92 if value <= 0.04045 else ((value + 0.055) / 1.055) ** 2.4

        red, green, blue = map(linear, rgb)
        return 0.2126 * red + 0.7152 * green + 0.0722 * blue

    def check_fill(token, extra):
        QApplication.processEvents()
        option = QStyleOptionButton()
        option.initFrom(pill)
        option.text = pill.text()
        option.state = QStyle.StateFlag.State_Enabled | QStyle.StateFlag.State_On | extra
        image = QImage(pill.size(), QImage.Format.Format_ARGB32)
        image.fill(0)
        painter = QPainter(image)
        try:
            pill.style().drawControl(QStyle.ControlElement.CE_PushButton, option, painter, pill)
        finally:
            painter.end()
        background = image.pixelColor(5, image.height() // 2)
        if token is not None:
            require(
                background.name() == theme.PALETTE[token],
                f"Native summary pill has incorrect {token} fill: {background.name()}",
            )
        foreground = min(
            (
                image.pixelColor(x, y).getRgb()[:3]
                for x in range(5, image.width() - 5)
                for y in range(5, image.height() - 5)
            ),
            key=luminance,
        )
        light, dark = sorted(
            (luminance(background.getRgb()[:3]), luminance(foreground)), reverse=True
        )
        contrast = (light + 0.05) / (dark + 0.05)
        require(
            contrast >= 4.5,
            f"Native summary pill contrast too low: {background.name()}, {contrast:.2f}:1",
        )
        return {"fill": background.name(), "contrast": round(contrast, 2)}

    try:
        # The installed MO2's QtTest extension may lack its native QtTest DLL.
        # Set the real widget's style states directly and inspect its paint.
        pill.setChecked(True)
        checked = check_fill("gold", QStyle.StateFlag.State_Raised)
        hovered = check_fill(
            "gold_hi", QStyle.StateFlag.State_Raised | QStyle.StateFlag.State_MouseOver
        )
        pill.setDown(True)
        pressed = check_fill(None, QStyle.StateFlag.State_Sunken | QStyle.StateFlag.State_MouseOver)
        return {"checked": checked, "hovered": hovered, "pressed": pressed}
    finally:
        sample.close()
        sample.deleteLater()


def check_reopen(parent, window, store, report):
    from PyQt6.QtCore import QCoreApplication, QEvent

    from keybind_manager import view
    from keybind_manager.ui import dialog

    page = window.web.page
    check_tools(window)
    report["browser_actions_absent"] = True
    click(page, "#groupButton")
    click(page, '[data-group="Mod"]')
    click(page, "#addFilter")
    click(page, "#tab-devices")
    click(page, '[data-option="devices"][data-value="Mouse"]')

    def choices_persisted():
        value = store.get("shared_browse_preferences", "{}")
        try:
            value = json.loads(value) if isinstance(value, str) else value
        except ValueError:
            return False
        return (
            isinstance(value, dict)
            and value.get("grouping") == "Mod"
            and value.get("facets", {}).get("devices") == ["Mouse"]
        )

    wait(choices_persisted, "Shared browsing preferences were not persisted", 20)
    for cycle in range(3):
        if cycle == 1:
            window.web.page.runJavaScript("document.querySelector('#closeApp').click()")
        else:
            window.close()
        wait(lambda: not dialog._SHOWN, "Shared window failed to close", 20)
        # This helper pumps a nested Qt loop. Explicitly dispatch pending
        # deletes so the previous page/profile retire before the next opens.
        for _ in range(3):
            QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete.value)
            QCoreApplication.processEvents()
        window = open_tool(parent)
        check_tools(window)
        wait(
            lambda: (
                javascript(
                    window.web.page,
                    "document.querySelector('#groupValue').textContent.trim() === 'Mod'",
                )
                and rows(window.web.page)
                == {b.id for b in window.result.binds if view.device(b) == "Mouse"}
            ),
            "Shared preferences not restored on reopen",
            20,
        )
        report["close_reopen_cycles"] = cycle + 1
    report["preferences_reopened"] = True
    report["reopened_rows"] = check_scan(window)
    require(
        report["reopened_rows"] == report["profile_rows"],
        "Reopen scan differs from profile baseline",
    )
    report["reopened"] = True
    return window


def run(org, parent, request, report):
    from PyQt6.QtCore import QCoreApplication, Qt, QTimer
    from PyQt6.QtWidgets import QApplication, QMessageBox

    from keybind_manager import plugin_tools, projection, view, viewer
    from keybind_manager.build_info import read_build
    from keybind_manager.ui.viewer_key import ViewerKeyDialog
    from keybind_manager.vfs import profile_saves

    target = request["target"]
    require(
        Path(org.basePath()).resolve() == Path(target["instance"]).resolve(), "Wrong MO2 instance"
    )
    require(org.profileName() == target["profile"] == org.profile().name(), "Wrong MO2 profile")
    require(read_build() == target["build"], "Wrong installed plugin build")
    install = Path(QCoreApplication.applicationFilePath()).resolve().parent
    require(
        Path(plugin_tools.__file__).resolve().parent == install / "plugins/keybind_manager",
        "Wrong plugin origin",
    )
    require(
        Path(org.overwritePath()).resolve() == Path(request["overwrite"]).resolve(),
        "Wrong Overwrite directory",
    )
    saves = [
        path
        for path in profile_saves(org, target["profile"])
        if Path(path).resolve() == Path(request["save"]).resolve()
    ]
    require(len(saves) == 1, "Selected save is unavailable in this profile")
    save = saves[0]
    original_store = plugin_tools._PersistentStore
    store = OverlayStore(original_store(org, "Keybind Manager"))
    plugin_tools._PersistentStore = lambda *_: store
    window = None

    def checkpoint():
        Path(request["report"]).with_name("progress.json").write_text(
            json.dumps(report, indent=2), encoding="utf-8"
        )

    try:
        try:
            report["native_hover_colors"] = check_native_hover(parent)
            report["native_hover"] = True
        except Exception as exc:
            report["blockers"].append(f"Native hover check: {exc}")
        checkpoint()
        window = open_tool(parent)
        page = window.web.page
        report["profile_rows"] = check_scan(window)
        require(report["profile_rows"] > 0, "No live rows")
        check_tools(window)
        report["browser_actions_absent"] = True
        checkpoint()
        if request.get("reopen_only"):
            window = check_reopen(parent, window, store, report)
            checkpoint()
            return

        mouse = {b.id for b in window.result.binds if view.device(b) == "Mouse"}
        click(page, "#addFilter")
        click(page, "#tab-devices")
        click(page, '[data-option="devices"][data-value="Mouse"]')
        wait(lambda: rows(page) == mouse, "Mouse facet differs from Python rows", 15)
        report["mouse_rows"] = len(mouse)
        checkpoint()
        reset(page)

        before = window.result
        click(page, "#refresh")
        wait(
            lambda: window.result is not before and not window._scan_active,
            "Live rescan did not finish",
        )
        report["rescan_rows"] = check_scan(window)
        require(
            report["rescan_rows"] == report["profile_rows"],
            "Profile scan count changed unexpectedly",
        )
        checkpoint()

        action(page, "selectSave")
        wait(
            lambda: window._save_browser is not None and not window._save_browser.loading,
            "Save browser did not load",
        )
        browser = window._save_browser
        require(browser.select_path(save), "Could not select requested save")
        browser.use_button.click()
        wait(
            lambda: (
                window.selected_save == save
                and not window._scan_active
                and window._save_browser is None
            ),
            "Selected-save scan did not finish",
        )
        report["saved_rows"] = check_scan(window)
        checkpoint()

        before = window.assume_defaults.isChecked()
        action(page, "setAssumedDefaults")
        wait(
            lambda: window.assume_defaults.isChecked() != before,
            "Assumed-default action did not reach Python",
        )
        report["assumed_rows"] = check_scan(window)
        action(page, "setAssumedDefaults")
        wait(lambda: window.assume_defaults.isChecked() == before, "Assumed-default restore failed")
        checkpoint()

        source = next(
            (
                b
                for b in window.result.binds
                if b.source.can_open and Path(b.source.real_path).is_file()
            ),
            None,
        )
        require(source is not None, "No openable native source in this scan")
        click(page, f'[data-row="{source.id}"]')
        action(page, "inspect")
        wait(
            lambda: javascript(
                page, "Boolean(document.querySelector('#modalBody .native-details'))"
            ),
            "Native inspector details did not reach the shared page",
            15,
        )
        click(page, "#modalDone")
        report["native_inspector"] = True
        opened = []
        window._open_at = lambda path, line, command: (
            opened.append((path, line)) or SimpleNamespace(ok=True, editor="Verification")
        )
        action(page, "openSource")
        wait(lambda: bool(opened), "Native source open did not reach the editor boundary", 15)
        require(
            opened[0] == (source.source.real_path, source.source.line),
            "Native source handle resolved incorrectly",
        )
        report["source_open"] = True
        located = []
        window._copy_source_path = lambda value: located.append(("copy", value.real_path))
        window._show_source_folder = lambda value: located.append(("folder", value.real_path))
        action(page, "copyPath")
        wait(lambda: bool(located), "Copy path did not resolve a native source", 15)
        action(page, "showFolder")
        wait(lambda: len(located) == 2, "Show folder did not resolve a native source", 15)
        require(
            located == [("copy", source.source.real_path), ("folder", source.source.real_path)],
            "Native source path resolved incorrectly",
        )
        report["source_location"] = True
        checkpoint()

        action(page, "setVisibility")
        wait(
            lambda: window.visibility_dialog.isVisible(),
            "Native visibility editor did not open",
            15,
        )
        contexts = window.visibility_dialog.contexts
        context = source.context
        selected = next(
            (
                contexts.item(i)
                for i in range(contexts.count())
                if contexts.item(i).text() == context
            ),
            None,
        )
        require(
            selected is not None and selected.checkState() == Qt.CheckState.Checked,
            "Visible context is missing from native editor",
        )
        selected.setCheckState(Qt.CheckState.Unchecked)
        wait(lambda: context in window._hidden, "Native visibility edit was not applied")
        wait(
            lambda: rows(page) == {b.id for b in window.result.binds},
            "Visibility edit did not update shared table",
            20,
        )
        selected = next(
            contexts.item(i) for i in range(contexts.count()) if contexts.item(i).text() == context
        )
        selected.setCheckState(Qt.CheckState.Checked)
        wait(lambda: context not in window._hidden, "Native visibility restore failed")
        window.visibility_dialog.accept()
        action(page, "contextRules")
        wait(lambda: window.contexts_window.isVisible(), "Native context editor did not open", 15)
        rules = window.contexts_window
        rules.overridden_only.setChecked(False)
        rules.filter_box.clear()
        combo = rules.mod_combo(source.mod)
        previous_override = combo.currentData()
        choice = next(
            i
            for i in range(combo.count())
            if combo.itemData(i) and combo.itemData(i) != previous_override
        )
        value = combo.itemData(choice)
        combo.setCurrentIndex(choice)
        combo.activated.emit(choice)
        wait(
            lambda: window._overrides["mods"].get(source.mod) == value,
            "Context override was not applied",
        )
        combo = rules.mod_combo(source.mod)
        previous_index = combo.findData(previous_override)
        combo.setCurrentIndex(previous_index)
        combo.activated.emit(previous_index)
        wait(
            lambda: window._overrides["mods"].get(source.mod, "") == previous_override,
            "Context override restore failed",
        )
        window.contexts_window.hide()
        report["native_editors"] = True

        click(page, "#coverage")
        wait(
            lambda: (
                getattr(window, "details_box", None) is not None and window.details_box.isVisible()
            ),
            "Native coverage details did not open",
            15,
        )
        window.details_box.accept()
        action(page, "viewerShortcut")
        picker = []

        def shortcut_open():
            picker[:] = [
                w
                for w in QApplication.topLevelWidgets()
                if isinstance(w, ViewerKeyDialog) and w.isVisible()
            ]
            return bool(picker)

        wait(shortcut_open, "Native viewer shortcut picker did not open", 15)
        picker[0].reject()
        report["shortcut_preview"] = True
        checkpoint()

        # The production callback publishes both snapshots to configured Overwrite.
        # The outer runner owns backup/restoration of both files.
        def dismiss_message():
            for widget in QApplication.topLevelWidgets():
                if isinstance(widget, QMessageBox) and widget.isVisible():
                    widget.accept()

        output = Path(org.overwritePath()) / viewer.EXPORT
        projected = Path(org.overwritePath()) / projection.EXPORT
        previous_id = publication_id(output)
        QTimer.singleShot(200, dismiss_message)
        action(page, "publish")
        wait(
            lambda: (
                (marker := publication_id(output))
                and marker != previous_id
                and marker == publication_id(projected)
                and viewer.save_choice(store.get(viewer.SAVE_CHOICES, ""), target["profile"])
                == Path(save).name
            ),
            "Selected-save publication did not complete",
            20,
        )
        data = json.loads(output.read_bytes())
        require(data["snapshot"]["mode"] == "save", "Published snapshot did not use selected save")
        report["published"] = True
        current = json.loads(projected.read_bytes())
        require(
            current["schema"] == 3
            and current["publicationId"] == data["publicationId"]
            and current["profile"] == data["profile"] == target["profile"]
            and current["generatedUtc"] == data["generatedUtc"]
            and current["snapshot"] == data["snapshot"]
            and current["snapshot"]["coverage"]["total"] == report["saved_rows"]
            and {row["id"] for row in current["rows"]} == {b.id for b in window.result.binds}
            and current["assumeDefaults"] == window.assume_defaults.isChecked(),
            "Published projection does not match the selected-save desktop scan",
        )
        report["paired_publication"] = True
        report["published_projection_rows"] = len(current["rows"])
        report["published_active_rows"] = len(data["binds"])
        Path(request["report"]).with_name("published-viewer.json").write_bytes(output.read_bytes())
        Path(request["report"]).with_name("published-projection.json").write_bytes(
            projected.read_bytes()
        )
        checkpoint()

        action(page, "clearSave")
        wait(
            lambda: not window.selected_save and not window._scan_active,
            "Clear-save scan did not finish",
        )
        report["cleared_rows"] = check_scan(window)
        require(
            json.loads(output.read_bytes())["unavailable"] is True
            and json.loads(projected.read_bytes())["unavailable"] is True
            and publication_id(output) == publication_id(projected),
            "Clearing the selected save did not invalidate both snapshot formats",
        )
        report["publication_invalidated"] = True
        require(
            report["cleared_rows"] == report["profile_rows"],
            "Clear-save scan differs from profile baseline",
        )
        window = check_reopen(parent, window, store, report)
    finally:
        if window is not None and not window._closing:
            window.reject()
        plugin_tools._PersistentStore = original_store


def startup(org, parent, path):
    from PyQt6.QtCore import QTimer

    request = json.loads(Path(path).read_text(encoding="utf-8"))
    report = {"run_id": request["run_id"], "phase": request["phase"], "blockers": []}
    try:
        run(org, parent, request, report)
    except Exception as exc:
        logging.exception("Shared desktop live check failed")
        report["blockers"].append(str(exc) or type(exc).__name__)
    finally:
        Path(request["report"]).write_text(json.dumps(report, indent=2), encoding="utf-8")
        QTimer.singleShot(0, parent.close)


def createPlugin():
    import mobase
    from PyQt6.QtCore import QTimer
    from PyQt6.QtGui import QIcon

    class SharedLiveChecks(mobase.IPluginTool):
        def init(self, organizer):
            path = os.environ.get("KBM_LIVE_REQUEST")
            if path:

                def ready(parent):
                    QTimer.singleShot(
                        0,
                        lambda: organizer.onNextRefresh(
                            lambda: QTimer.singleShot(0, lambda: startup(organizer, parent, path)),
                            True,
                        ),
                    )

                return organizer.onUserInterfaceInitialized(ready)
            return True

        def name(self):
            return "Keybind Manager shared live checks"

        displayName = name
        description = name
        tooltip = name

        def author(self):
            return "Keybind Manager contributors"

        def version(self):
            return mobase.VersionInfo(1, 0, 0)

        def icon(self):
            return QIcon()

        def settings(self):
            return []

        def setParentWidget(self, _widget):
            pass

        def display(self):
            pass

    return SharedLiveChecks()
