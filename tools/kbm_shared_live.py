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


def group_membership(groups):
    """Compare exact group identity and membership independently of sort order."""
    membership = {}
    for group in groups:
        identity = json.dumps(
            [
                int(value) if isinstance(value, float) and value.is_integer() else value
                for value in group["identity"]
            ],
            ensure_ascii=False,
            separators=(",", ":"),
        )
        require(identity not in membership, f"Duplicate group identity: {identity}")
        membership[identity] = sorted(int(row) for row in group["rowIds"])
    return membership


def check_shared_only(window):
    """The active shared dialog must no longer construct a classic browse tree."""
    require(hasattr(window, "web"), "Shared WebEngine host is missing")
    leftovers = [
        name
        for name in ("tree", "model", "sidebar", "filter_panel", "detail", "_main_page")
        if hasattr(window, name)
    ]
    require(
        not leftovers, "Shared dialog still constructs classic widgets: " + ", ".join(leftovers)
    )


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
    return {
        int(row)
        for row in (
            javascript(
                page,
                "Array.from(document.querySelectorAll('#rows [data-row]'), r=>Number(r.dataset.row))",
            )
            or []
        )
    }


def reset(page):
    click(page, "#reset")
    set_grouping(page, "None")


def set_grouping(page, name):
    if javascript(
        page, f"document.querySelector('#groupValue').textContent.trim() === {json.dumps(name)}"
    ):
        return
    if javascript(page, "document.querySelector('#groupMenu').hidden"):
        click(page, "#groupButton")
    click(page, f"[data-group={json.dumps(name)}]")


def registered_tool():
    import gc

    from keybind_manager.plugin_tools import KeybindManagerTool

    instances = [
        obj
        for obj in gc.get_objects()
        if type(obj) is KeybindManagerTool and obj._organizer is not None
    ]
    require(len(instances) == 1, "The registered Keybind Manager tool was not uniquely found")
    return instances[0]


def shown_dialogs():
    from keybind_manager.ui import native_host

    return native_host._SHOWN


def open_tool(parent):
    from PyQt6.QtGui import QAction

    from keybind_manager.ui.shared_dialog import SharedKeybindDialog

    actions = [
        a
        for a in parent.findChildren(QAction)
        if a.text().replace("&", "").strip() == "Keybind Manager" and a.isEnabled()
    ]
    tool = registered_tool()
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
    registry = shown_dialogs()
    wait(lambda: registry.get("dialog") is not None, "Tool window did not open", 15)
    window = registry["dialog"]
    require(
        isinstance(window, SharedKeybindDialog),
        "Installed tool did not use the shared dialog",
    )
    wait_page_ready(window)
    return window


def wait_page_ready(window):
    """Wait for the real WebChannel connection and rendered host snapshot."""
    wait(
        lambda: window.web is not None and window.web._ready,
        "WebEngine host did not connect",
        30,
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


def check_scan(window):
    page = window.web.page
    reset(page)
    expected = {b.id for b in window.result.binds}
    wait(lambda: rows(page) == expected, "Shared table does not match the visible Python scan", 20)
    return len(expected)


def verify_runtime(window, request, install):
    """Recheck the native renderer and both loaded bindings against their pinned origins."""
    from keybind_manager.ui import web_runtime
    from keybind_manager.webview_renderer_cache import _sha256

    runtime = window._runtime
    cache = Path(request["renderer_cache"]).resolve()
    support = Path(request["support"]).resolve()
    version = web_runtime._installed_runtime()
    variant = web_runtime._variant(support, version)
    require(runtime.install == install, "Wrong native renderer installation")
    require(
        runtime.renderer.parent == cache and runtime.bindings.parent == cache / "bindings",
        "Loaded renderer does not use the requested cache",
    )
    sources = web_runtime._binding_sources(support, variant)
    bindings = {name: _sha256(path) for name, path in sources.items()}
    native = web_runtime._renderer_sources(install, variant)
    renderer = {name: _sha256(path) for name, path in native.items()}
    for directory, hashes in ((runtime.bindings, bindings), (runtime.renderer, renderer)):
        require(
            all(_sha256(directory / name) == digest for name, digest in hashes.items()),
            "Cached WebEngine files differ from their origins",
        )
    for module, name in (
        (runtime.core, "QtWebEngineCore.pyd"),
        (runtime.widgets, "QtWebEngineWidgets.pyd"),
    ):
        require(
            Path(module.__file__).resolve() == runtime.bindings / name,
            "Loaded WebEngine binding is outside the verified cache",
        )
    return {
        "mo2": variant.mo2,
        **version,
        "renderer_cache": runtime.renderer.name,
        "bindings_cache": runtime.bindings.name,
        "native_file_count": len(renderer),
        "binding_hashes": bindings,
    }


def check_keyboard_focus(window):
    """Exercise the shared search shortcut and typing using Qt key events."""
    from PyQt6.QtCore import QCoreApplication, QEvent, Qt
    from PyQt6.QtGui import QKeyEvent

    page = window.web.page
    view = window.web.view
    window.activateWindow()
    view.setFocus()
    javascript(page, "document.querySelector('#reset').focus()")
    wait(
        lambda: javascript(page, "document.activeElement === document.querySelector('#reset')"),
        "Shared reset control could not receive focus",
        15,
    )
    focus = view.focusProxy() or view

    def key_click(key, text):
        for kind in (QEvent.Type.KeyPress, QEvent.Type.KeyRelease):
            event = QKeyEvent(kind, key, Qt.KeyboardModifier.NoModifier, text)
            QCoreApplication.sendEvent(focus, event)

    key_click(Qt.Key.Key_Slash, "/")
    wait(
        lambda: javascript(page, "document.activeElement === document.querySelector('#query')"),
        "Shared search shortcut did not move the focus",
        15,
    )
    key_click(Qt.Key.Key_Q, "q")
    wait(
        lambda: javascript(page, "document.querySelector('#query').value === 'q'"),
        "Shared search did not receive Qt keyboard input",
        15,
    )
    check_scan(window)


def check_renderer_recovery(window):
    """Exercise production recovery with a controlled failure notification."""
    previous = window.web
    previous_result = window.result
    previous_session = window._session
    expected = len(previous_result.binds)
    previous._failure("Controlled qualification renderer failure")
    require(
        window.web is None
        and window._web_unavailable
        and window._pages.currentWidget() == window._recovery_page
        and window.retry_btn.isVisible()
        and window.retry_btn.isEnabled(),
        "Renderer failure did not present the native retry control",
    )
    window.retry_btn.click()
    wait(
        lambda: (
            window.web is not None
            and window.web is not previous
            and window._session != previous_session
            and window.result is not None
            and window.result is not previous_result
            and not window._scan_active
        ),
        "Retry did not create a new renderer and rescan",
    )
    wait_page_ready(window)
    require(check_scan(window) == expected, "Recovered renderer changed the visible row count")


def check_tools(window):
    """Check the installed shared Tools menu and native actions."""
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
    capabilities = window._capabilities()
    require(
        capabilities.get("publish") is True
        and "openBrowser" not in capabilities
        and "exportHtml" not in capabilities,
        "Native host still advertises an external browser operation",
    )


def _ms(start):
    return round((time.perf_counter() - start) * 1000, 2)


def _choices(result):
    return {
        "devices": "Mouse",
        "sources": next(iter(sorted({b.source.kind for b in result.binds}))),
        "setIns": next(iter(sorted({b.source.set_in.value for b in result.binds}))),
    }


def _shared_groups(page):
    return group_membership(
        javascript(
            page,
            """(() => {
              const groups = [];
              for (const row of document.querySelectorAll('#rows tr')) {
                const header = row.querySelector('[data-group-key]');
                if (header) groups.push({identity: JSON.parse(header.dataset.groupKey), rowIds: []});
                else if (row.dataset.row && groups.length) groups.at(-1).rowIds.push(Number(row.dataset.row));
              }
              return groups;
            })()""",
        )
    )


def shared_browse(window, choices, timings):
    """Read actual WebEngine grouping, facet counts and filtered DOM rows."""
    page = window.web.page
    reset(page)
    evidence = {"groups": {}, "facets": {}}
    for grouping in ("Key", "Mod"):
        click(page, "#groupButton")
        click(page, f'[data-group="{grouping}"]')
        evidence["groups"][grouping] = _shared_groups(page)
    reset(page)
    for name, label in choices.items():
        click(page, "#addFilter")
        click(page, f"#tab-{name}")
        selector = f'[data-option="{name}"]'
        counts = javascript(
            page,
            f"Object.fromEntries(Array.from(document.querySelectorAll({json.dumps(selector)}), "
            "b=>[b.dataset.value, Number(b.dataset.count)]))",
        )
        start = time.perf_counter()
        click(page, f"{selector}[data-value={json.dumps(label)}]")
        evidence["facets"][name] = {
            "counts": {label: int(count) for label, count in counts.items()},
            "rowIds": sorted(rows(page)),
        }
        timings[f"{name}_web_click_readback_ms"] = _ms(start)
        reset(page)
    evidence["findings"] = {}
    for finding in ("conflicts", "overlaps"):
        click(page, f'[data-finding="{finding}"]')
        evidence["findings"][finding] = sorted(rows(page))
        reset(page)
    return evidence


def verify_browsing(window, timings):
    """Compare the live page's displayed groups and facets to the engine result."""
    from keybind_manager import view
    from keybind_manager.scanner import summary_with_rows

    result = window.result
    choices = _choices(result)
    observed = shared_browse(window, choices, timings)
    for grouping in ("Key", "Mod"):
        expected = group_membership(
            {"identity": list(group.identity), "rowIds": [b.id for b in group.binds]}
            for group in view.group(result.binds, result, grouping)
        )
        require(observed["groups"][grouping] == expected, f"{grouping} grouping differs from scan")
    for name, field, count in (
        ("devices", "devices", view.device_counts),
        ("sources", "sources", view.source_counts),
        ("setIns", "set_ins", view.set_in_counts),
    ):
        facet = observed["facets"][name]
        flt = view.Filter(**{field: frozenset({choices[name]})})
        require(
            facet["counts"] == dict(count(result.binds, view.Filter(), result)),
            f"{name} facet counts differ from scan",
        )
        require(
            facet["rowIds"] == sorted(b.id for b in result.binds if flt.accepts(b, result)),
            f"{name} facet rows differ from scan",
        )
    _, members = summary_with_rows(result)
    for finding, selected in observed["findings"].items():
        require(selected == sorted(members[finding]), f"{finding} rows differ from scan")


PUBLICATION_SUCCESS = "Viewer snapshot published"


def take_publication_message(window):
    """Dismiss only an owned publication result, retaining its outcome and details."""
    from PyQt6.QtWidgets import QApplication, QMessageBox

    for widget in QApplication.topLevelWidgets():
        if (
            isinstance(widget, QMessageBox)
            and widget.isVisible()
            and widget.parent() is window
            and widget.windowTitle()
            in (PUBLICATION_SUCCESS, "Cannot publish viewer snapshot", "Save changed")
        ):
            result = widget.windowTitle(), widget.text()
            widget.accept()
            return result
    return None


def wait_for_publication(window, completed):
    """Service an owned, asynchronous publication confirmation until the action completes."""
    from PyQt6.QtCore import QTimer

    messages = []

    def collect():
        result = take_publication_message(window)
        if result is not None:
            messages.append(result)

    timer = QTimer(window)
    timer.timeout.connect(collect)
    timer.start(100)
    try:
        action(window.web.page, "publish")
        wait(
            lambda: messages and (messages[-1][0] != PUBLICATION_SUCCESS or completed()),
            "Selected-save publication did not complete",
            20,
        )
    finally:
        timer.stop()
    for title, detail in messages:
        require(title == PUBLICATION_SUCCESS, f"{title}: {detail}")


def publication_id(path):
    try:
        data = json.loads(path.read_bytes())
    except (OSError, ValueError):
        return None
    return data.get("publicationId") if isinstance(data, dict) else None


def check_reopen(parent, window, store, report):
    from PyQt6.QtCore import QCoreApplication, QEvent

    from keybind_manager import view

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
        wait(lambda: not shown_dialogs(), "Shared window failed to close", 20)
        # This helper pumps a nested Qt loop. Explicitly dispatch pending
        # deletes so the previous page/profile retire before the next opens.
        for _ in range(3):
            QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete.value)
            QCoreApplication.processEvents()
        window = open_tool(parent)
        if report.get("shared_only_host"):
            check_shared_only(window)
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


def confirm_classic_retired():
    """Check the installed package and public tool settings after the cutover."""
    from importlib.util import find_spec

    name = "keybind_manager.ui.dialog"
    require(find_spec(name) is None, "Classic dialog still installed")
    settings = registered_tool().settings()
    require(all(hasattr(setting, "key") for setting in settings), "Cannot inspect plugin settings")
    keys = [setting.key() if callable(setting.key) else setting.key for setting in settings]
    require("legacy_dialog" not in keys, "Classic route remains selectable")


def check_process_preferences(parent, request, report):
    """Write or read the real MO2 persistent store in one owned process."""
    from keybind_manager import view

    window = open_tool(parent)
    store = window._store
    page = window.web.page
    phase = request["phase"]
    report["pid"] = os.getpid()
    try:
        if phase == "shared-persistence-write":
            previous_group = store.get("group_by", "Key")
            expected = {
                "grouping": "Mod" if previous_group != "Mod" else "Key",
                "device": "Mouse",
            }
            reset(page)
            set_grouping(page, expected["grouping"])
            click(page, "#addFilter")
            click(page, "#tab-devices")
            click(page, '[data-option="devices"][data-value="Mouse"]')
        else:
            expected = request["expected"]
        grouping, device = expected["grouping"], expected["device"]

        def preferences_match():
            value = store.get("shared_browse_preferences", "{}")
            try:
                prefs = json.loads(value) if isinstance(value, str) else value
            except ValueError:
                return False
            return (
                isinstance(prefs, dict)
                and prefs.get("grouping") == grouping
                and prefs.get("facets", {}).get("devices") == [device]
                and store.get("group_by", "") == grouping
                and store.get("device", "") == device
            )

        wait(preferences_match, "Real persistent browsing preferences do not match", 20)
        wait(
            lambda: (
                javascript(
                    page,
                    f"document.querySelector('#groupValue').textContent.trim() === {json.dumps(grouping)}",
                )
                and rows(page) == {b.id for b in window.result.binds if view.device(b) == device}
            ),
            "Persisted preference not reflected by the rendered grouping and rows",
            20,
        )
        window.close()
        wait(lambda: not shown_dialogs(), "Persistent preference dialog did not close", 20)
        require(preferences_match(), "Persistent browsing preference changed during close")
        if phase == "shared-persistence-write":
            report["expected"] = expected
            report["preferences_written"] = True
        else:
            report["preferences_read"] = True
    finally:
        if not window._closing:
            window.reject()


def run(org, parent, request, report):
    from PyQt6.QtCore import QCoreApplication, Qt
    from PyQt6.QtWidgets import QApplication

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
    if request["phase"] in ("shared-persistence-write", "shared-persistence-read"):
        check_process_preferences(parent, request, report)
        return
    original_store = plugin_tools._PersistentStore
    store = OverlayStore(original_store(org, "Keybind Manager"))
    plugin_tools._PersistentStore = lambda *_: store
    window = None
    timings = {}
    report["timings_ms"] = timings

    def checkpoint():
        Path(request["report"]).with_name("progress.json").write_text(
            json.dumps(report, indent=2), encoding="utf-8"
        )

    try:
        confirm_classic_retired()
        report["classic_retired"] = True
        checkpoint()
        start = time.perf_counter()
        window = open_tool(parent)
        timings["shared_construct_open_scan_and_page_ms"] = _ms(start)
        check_shared_only(window)
        report["shared_only_host"] = True
        report["profile_rows"] = check_scan(window)
        require(report["profile_rows"] > 0, "No live rows")
        check_tools(window)
        report["browser_actions_absent"] = True
        checkpoint()
        if request.get("package_qualification"):
            report["runtime"] = verify_runtime(window, request, install)
            report["runtime_verified"] = True
            checkpoint()
            check_keyboard_focus(window)
            report["keyboard_focus"] = True
            checkpoint()
            check_renderer_recovery(window)
            report["controlled_renderer_recovery"] = True
            checkpoint()
        page = window.web.page
        if request.get("reopen_only"):
            window = check_reopen(parent, window, store, report)
            checkpoint()
            return

        report["mouse_rows"] = sum(view.device(b) == "Mouse" for b in window.result.binds)
        verify_browsing(window, timings.setdefault("shared_profile", {}))
        report["profile_browsing"] = True
        checkpoint()

        before = window.result
        start = time.perf_counter()
        click(page, "#refresh")
        wait(
            lambda: window.result is not before and not window._scan_active,
            "Live rescan did not finish",
        )
        report["rescan_rows"] = check_scan(window)
        timings["shared_rescan_and_page_readback_ms"] = _ms(start)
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
        start = time.perf_counter()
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
        timings["shared_select_save_scan_and_page_ms"] = _ms(start)
        verify_browsing(window, timings.setdefault("shared_save", {}))
        report["save_browsing"] = True
        checkpoint()

        before = window.assumes_defaults
        action(page, "setAssumedDefaults")
        wait(
            lambda: window.assumes_defaults != before,
            "Assumed-default action did not reach Python",
        )
        report["assumed_rows"] = check_scan(window)
        action(page, "setAssumedDefaults")
        wait(lambda: window.assumes_defaults == before, "Assumed-default restore failed")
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
        output = Path(org.overwritePath()) / viewer.EXPORT
        projected = Path(org.overwritePath()) / projection.EXPORT
        previous_id = publication_id(output)
        wait_for_publication(
            window,
            lambda: (
                (marker := publication_id(output))
                and marker != previous_id
                and marker == publication_id(projected)
                and viewer.save_choice(store.get(viewer.SAVE_CHOICES, ""), target["profile"])
                == Path(save).name
            ),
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
            and current["assumeDefaults"] == window.assumes_defaults,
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
