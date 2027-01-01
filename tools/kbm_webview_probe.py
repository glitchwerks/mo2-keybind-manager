"""Opt-in installed MO2 helper for the embedded WebEngine prototype."""

import hashlib
import importlib
import json
import logging
import os
import time
from contextlib import ExitStack
from datetime import datetime, timedelta
from pathlib import Path
from types import ModuleType
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    import mobase
    from PyQt6.QtWidgets import QWidget

REQUEST_ENV = "KBM_WEBVIEW_PROBE_REQUEST"
TITLE = "Keybind Manager WebView prototype"
VIEWER_PATH = "SKSE/Plugins/KeybindManager/viewer.json"
BINDING_FILES = ("QtWebEngineCore.pyd", "QtWebEngineWidgets.pyd")
FORWARDER = "python3.dll"
PAGE_FILES = (
    "index.html",
    "viewer.css",
    "legacy-snapshot.js",
    "viewer.js",
    "adapter.js",
    "fonts/Cinzel-Medium.ttf",
    "fonts/BarlowSemiCondensed-Medium.ttf",
)
REQUIRED_CHECKS = (
    "snapshot",
    "fonts",
    "search",
    "keyboard_focus",
    "device",
    "context",
    "mod",
    "refresh",
    "bridge_denial",
    "url_policy",
    "reopen",
)
RENDERER_ENVIRONMENT = {
    "QTWEBENGINEPROCESS_PATH",
    "QTWEBENGINE_RESOURCES_PATH",
    "QTWEBENGINE_LOCALES_PATH",
}


def require(condition: object, message: str) -> None:
    """Stop the probe at an unverified condition."""
    if not condition:
        raise RuntimeError(message)


def configure_renderer(request: dict[str, Any]) -> None:
    """Set only the owned renderer's paths when the MO2 plugin initializes."""
    values = request.get("renderer_environment")
    if values is None:
        return
    require(set(values) == RENDERER_ENVIRONMENT, "Unexpected renderer environment")
    require(Path(values["QTWEBENGINEPROCESS_PATH"]).is_file(), "Renderer executable missing")
    require(
        all(
            Path(values[name]).is_dir()
            for name in RENDERER_ENVIRONMENT - {"QTWEBENGINEPROCESS_PATH"}
        ),
        "Renderer resources missing",
    )
    os.environ.update(values)


def snapshot_labels(data: dict[str, Any]) -> dict[str, str]:
    """Derive the full expected viewer captions from the exported snapshot."""
    snapshot = data["snapshot"]
    coverage = snapshot["coverage"]
    mode = "Profile-only snapshot"
    if snapshot["mode"] == "save":
        mode = f"Selected save snapshot: {snapshot['save']} · Loaded save unknown"
    warnings = "warning" if coverage["warnings"] == 1 else "warnings"
    return {
        "profile": f"Profile: {data['profile']}",
        "snapshotMode": mode,
        "snapshotNotice": snapshot["notice"],
        "snapshotCoverage": (
            f"{coverage['active']}/{coverage['total']} active · {coverage['unbound']} unbound omitted · "
            f"{coverage['other']} other inactive omitted · {coverage['saved']} save-backed · "
            f"{coverage['hidden']} hidden · {coverage['unread']} mods unread · "
            f"{coverage['partial']} partial mods · {coverage['skipped']} library binds skipped · "
            f"{coverage['warnings']} {warnings}"
        ),
    }


class SnapshotSource:
    """Serve one logical file from memory and record fresh refresh requests."""

    def __init__(self, data: dict[str, Any]) -> None:
        self.data = data
        self.reads = 0
        self.denied = 0

    def read(self, path: str) -> str:
        """Return only the exact viewer export, with a new test timestamp on refresh."""
        if path != VIEWER_PATH:
            self.denied += 1
            return ""
        data = self.data.copy()
        stamp = datetime.fromisoformat(data["generatedUtc"])
        data["generatedUtc"] = (stamp + timedelta(seconds=self.reads)).isoformat(timespec="seconds")
        self.reads += 1
        return json.dumps(data, ensure_ascii=False)


def installed_target(org: "mobase.IOrganizer") -> dict[str, str | None]:
    """Confirm the loaded production plugin comes from the intended installation."""
    from PyQt6.QtCore import QCoreApplication

    from keybind_manager import plugin_tools
    from keybind_manager.build_info import read_build

    install = Path(QCoreApplication.applicationFilePath()).resolve().parent
    package = install / "plugins" / "keybind_manager"
    require(Path(plugin_tools.__file__).resolve().parent == package, "Unexpected plugin path")
    profile = org.profileName()
    require(profile and profile == org.profile().name(), "No stable active profile")
    return {
        "install": str(install),
        "instance": str(Path(org.basePath()).resolve()),
        "profile": profile,
        "version": plugin_tools.VERSION.canonicalString(),
        "build": read_build(),
    }


def load_webengine(
    folder: Path, report: dict[str, Any], expected_runtime: dict[str, str]
) -> tuple[ModuleType, ModuleType]:
    """Load only the two staged extensions using MO2's own Qt and PyQt runtime."""
    import PyQt6
    from PyQt6 import QtCore, QtGui, QtWebChannel

    require(folder.is_dir() and not folder.is_symlink(), "Invalid binding directory")
    require(
        {p.name for p in folder.iterdir()} == {*BINDING_FILES, FORWARDER},
        "Unexpected staged binding files",
    )
    require(
        all(p.is_file() and not p.is_symlink() for p in folder.iterdir()),
        "Invalid staged binding files",
    )
    report["runtime"] = {
        "python": os.sys.version,
        "qt_runtime": QtCore.qVersion(),
        "qt_compile": QtCore.QT_VERSION_STR,
        "pyqt": QtCore.PYQT_VERSION_STR,
        "webchannel": QtWebChannel.__file__,
        "share_opengl_contexts": QtCore.QCoreApplication.testAttribute(
            QtCore.Qt.ApplicationAttribute.AA_ShareOpenGLContexts
        ),
        "global_opengl_share_context": QtGui.QOpenGLContext.globalShareContext() is not None,
        "renderer_environment": {
            name: os.environ.get(name) for name in sorted(RENDERER_ENVIRONMENT)
        },
    }
    python = ".".join(str(part) for part in os.sys.version_info[:3])
    require(
        python == expected_runtime["python"]
        and report["runtime"]["qt_runtime"] == expected_runtime["qt"]
        and report["runtime"]["qt_compile"] == expected_runtime["qt"]
        and report["runtime"]["pyqt"] == expected_runtime["pyqt"],
        "Installed Python, Qt or PyQt does not match the selected runtime variant",
    )
    install = Path(QtCore.QCoreApplication.applicationFilePath()).resolve().parent
    native = install / "dlls"
    embedded = install / "plugins" / "plugin_python" / "dlls"
    require((native / "Qt6WebEngineCore.dll").is_file(), "MO2 WebEngine runtime is missing")
    python_dll = f"python{os.sys.version_info.major}{os.sys.version_info.minor}.dll"
    require((embedded / python_dll).is_file(), "MO2 embedded Python runtime is missing")
    report["runtime"]["dll_search_paths"] = [str(native), str(embedded), str(folder)]
    previous_path = PyQt6.__path__
    PyQt6.__path__ = [str(folder), *previous_path]
    try:
        with ExitStack() as stack:
            for directory in (native, embedded, folder):
                stack.enter_context(os.add_dll_directory(str(directory)))
            core = importlib.import_module("PyQt6.QtWebEngineCore")
            widgets = importlib.import_module("PyQt6.QtWebEngineWidgets")
        require(
            Path(core.__file__).resolve() == folder / BINDING_FILES[0]
            and Path(widgets.__file__).resolve() == folder / BINDING_FILES[1],
            "WebEngine modules were loaded from unexpected locations",
        )
        for name in ("qWebEngineVersion", "qWebEngineChromiumVersion"):
            if hasattr(core, name):
                report["runtime"][name] = getattr(core, name)()
        report["runtime"]["webengine_extensions"] = [core.__file__, widgets.__file__]
        return core, widgets
    finally:
        PyQt6.__path__ = previous_path


def checkpoint(folder: Path, report: dict[str, Any], stage: str) -> None:
    """Keep the last completed native-host step even if Qt exits abruptly."""
    report["stage"] = stage
    (folder / "checkpoint.json").write_text(json.dumps(report, indent=2), encoding="utf-8")


def run_webview(
    parent: "QWidget",
    folder: Path,
    snapshot: dict[str, Any],
    report: dict[str, Any],
    expected_runtime: dict[str, str],
    screenshot: str | Path | None = None,
) -> None:
    """Exercise the real in-process Chromium page and its narrow WebChannel."""
    from PyQt6 import QtCore, QtGui, QtWebChannel, QtWidgets, sip

    core, widgets = load_webengine(folder / "bindings", report, expected_runtime)
    checkpoint(folder, report, "bindings imported")
    page_dir = folder / "page"
    denied_resource = page_dir / "probe-denied.js"
    denied_resource.write_text("window.deniedResourceExecuted = true;", encoding="utf-8")
    entry = QtCore.QUrl.fromLocalFile(str(page_dir / "index.html"))
    local_urls = {QtCore.QUrl.fromLocalFile(str(page_dir / f)).toString() for f in PAGE_FILES}
    permitted = local_urls | {
        "qrc:///qtwebchannel/qwebchannel.js",
        "qrc:/qtwebchannel/qwebchannel.js",
    }
    checks = report["checks"]
    source = SnapshotSource(snapshot)
    requests = {"allowed": 0, "blocked": 0}
    report["requests"] = requests
    report["console"] = []
    report["page_loads"] = []
    report["renderer_pids"] = []
    report["renderer_terminations"] = []
    failed_views = []

    class Interceptor(core.QWebEngineUrlRequestInterceptor):
        def interceptRequest(self, info):
            allowed = info.requestUrl().toString() in permitted
            requests["allowed" if allowed else "blocked"] += 1
            if not allowed:
                info.block(True)

    class Page(core.QWebEnginePage):
        def acceptNavigationRequest(self, url, _kind, main_frame):
            return main_frame and url == entry

        def createWindow(self, _kind):
            return None

        def javaScriptConsoleMessage(self, level, message, line, _source):
            report["console"].append({"level": str(level), "message": message, "line": line})

    class Bridge(QtCore.QObject):
        @QtCore.pyqtSlot(str, result=str)
        def readSnapshot(self, path):
            return source.read(path)

    def wait_ms(milliseconds):
        loop = QtCore.QEventLoop()
        QtCore.QTimer.singleShot(milliseconds, loop.quit)
        loop.exec()

    def js(page, script):
        result = []
        loop = QtCore.QEventLoop()
        timer = QtCore.QTimer()
        timer.setSingleShot(True)
        timer.timeout.connect(loop.quit)

        def received(value):
            result.append(value)
            loop.quit()

        timer.start(15000)
        page.runJavaScript(script, received)
        if not result:
            loop.exec()
        timer.stop()
        require(result, "JavaScript evaluation timeout")
        return result[0]

    def wait_until(page, script):
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline:
            if js(page, script):
                return
            wait_ms(100)
        raise RuntimeError("Timed out waiting for viewer readiness")

    def rows(page):
        return js(page, "document.querySelectorAll('#list .bind').length")

    def create_view():
        dialog = QtWidgets.QDialog(parent)
        profile = core.QWebEngineProfile()
        view = widgets.QWebEngineView(dialog)
        page = Page(profile, view)
        view.setPage(page)
        page.loadFinished.connect(lambda ok: report["page_loads"].append(bool(ok)))
        page.renderProcessPidChanged.connect(lambda pid: report["renderer_pids"].append(pid))
        page.renderProcessTerminated.connect(
            lambda status, code: report["renderer_terminations"].append(
                {"status": str(status), "code": code}
            )
        )
        interceptor = Interceptor(profile)
        profile.setUrlRequestInterceptor(interceptor)
        profile.downloadRequested.connect(lambda download: download.cancel())
        settings = page.settings()
        attributes = core.QWebEngineSettings.WebAttribute
        for attribute in (
            attributes.LocalContentCanAccessRemoteUrls,
            attributes.JavascriptCanOpenWindows,
            attributes.JavascriptCanAccessClipboard,
            attributes.JavascriptCanPaste,
        ):
            settings.setAttribute(attribute, False)
        bridge = Bridge(page)
        channel = QtWebChannel.QWebChannel(page)
        channel.registerObject("snapshot", bridge)
        page.setWebChannel(channel)
        dialog.setWindowTitle(TITLE)
        dialog.resize(1280, 800)
        layout = QtWidgets.QVBoxLayout(dialog)
        layout.addWidget(view)
        dialog.show()
        expected_load_index = len(report["page_loads"])
        view.load(entry)
        checkpoint(folder, report, "view created")
        deadline = time.monotonic() + 45
        while len(report["page_loads"]) == expected_load_index and time.monotonic() < deadline:
            wait_ms(100)
        checkpoint(folder, report, "page load waited")
        if len(report["page_loads"]) == expected_load_index or not report["page_loads"][-1]:
            message = "WebEngine page did not finish loading successfully"
            report["blockers"].append(message)
            close_view((dialog, profile, page, (view, interceptor, bridge, channel)), failed=True)
            checkpoint(folder, report, "page load failed")
            raise RuntimeError(message)
        # Retain Python ownership throughout the view's lifetime.
        return dialog, profile, page, (view, interceptor, bridge, channel)

    def close_view(view_parts, *, failed=False):
        dialog, profile, _, _ = view_parts
        if failed or report["renderer_terminations"]:
            # A crashed renderer is an unresolved host failure. Keep its Qt
            # objects alive until application shutdown, avoiding synchronous
            # WebEngine destruction from inside this startup callback.
            failed_views.append(view_parts)
            parent._kbm_webview_failed_views = failed_views
            report["failed_view_cleanup_deferred"] = True
            checkpoint(folder, report, "failed view cleanup deferred")
            dialog.hide()
            return
        dialog.close()
        sip.delete(dialog)
        wait_ms(100)
        sip.delete(profile)
        wait_ms(100)

    data = snapshot["binds"]
    require(bool(data), "No active bindings to render")
    coverage = snapshot["snapshot"]["coverage"]
    labels = snapshot_labels(snapshot)
    expected_rows = [
        [
            row["action"],
            row["mod"],
            row["context"],
            row["keys"],
            "Source: " + row["source"] + " · Set in: " + row["setIn"],
        ]
        for row in data
    ]

    def ready(page):
        wait_until(
            page,
            """
            document.querySelector('#profile')?.textContent.startsWith('Profile: ')
                && !document.querySelector('#refresh')?.disabled
        """,
        )
        require(rows(page) == len(data), "Rendered binding count differs from exported data")
        for element, expected in labels.items():
            require(
                js(page, f"document.getElementById({json.dumps(element)}).textContent") == expected,
                f"Rendered {element} differs from exported snapshot",
            )

    parts = create_view()
    try:
        _, _, page, _ = parts
        checkpoint(folder, report, "page loaded")
        ready(page)
        observed = js(
            page,
            """
            [...document.querySelectorAll('#list .bind')].map(row => [
              row.firstChild.firstChild.textContent, row.firstChild.lastChild.textContent,
              row.children[1].textContent,
              [...row.querySelectorAll('kbd')].map(key => key.textContent), row.title])
        """,
        )
        require(observed == expected_rows, "Rendered row contents differ from the export")
        report["coverage"] = coverage
        report["snapshot_labels_verified"] = True
        checks["snapshot"] = True
        wait_until(
            page,
            """
            document.fonts.status === 'loaded' &&
            ['Cinzel', 'Barlow'].every(name =>
              [...document.fonts].some(font => font.family === name && font.status === 'loaded'))
        """,
        )
        checks["fonts"] = True
        if screenshot:
            report["screenshot_saved"] = parts[0].grab().save(str(screenshot), "PNG")

        target = data[0]
        # Use a known row and a deliberately unmatched query to exercise the actual input.
        query = target["action"].split()[0]
        result = js(
            page,
            f"""
            (() => {{
              const input = document.querySelector('#query');
              input.value = {json.dumps(query)};
              input.dispatchEvent(new Event('input'));
              return [...document.querySelectorAll('#list .bind')].some(row =>
                row.firstChild.firstChild.textContent === {json.dumps(target["action"])});
            }})()
        """,
        )
        require(result, "Search did not find the expected action")
        js(
            page,
            """
            document.querySelector('#query').value = '__kbm_webview_no_match__';
            document.querySelector('#query').dispatchEvent(new Event('input'));
        """,
        )
        require(rows(page) == 0, "Unmatched search did not clear the list")
        js(page, "document.querySelector('#reset').click()")
        require(rows(page) == len(data), "Reset did not restore rows")
        checks["search"] = True

        dialog, _, _, (view, _, _, _) = parts
        dialog.activateWindow()
        view.setFocus()
        wait_ms(100)
        focus = view.focusProxy() or view

        def key_click(key, text=""):
            for kind in (QtCore.QEvent.Type.KeyPress, QtCore.QEvent.Type.KeyRelease):
                event = QtGui.QKeyEvent(kind, key, QtCore.Qt.KeyboardModifier.NoModifier, text)
                QtCore.QCoreApplication.sendEvent(focus, event)

        key_click(QtCore.Qt.Key.Key_Slash, "/")
        wait_until(page, "document.activeElement === document.querySelector('#query')")
        key_click(QtCore.Qt.Key.Key_Return, "\r")
        wait_until(page, "document.querySelector('#mods').contains(document.activeElement)")
        key_click(QtCore.Qt.Key.Key_Right)
        wait_until(page, "document.activeElement === document.querySelector('#list')")
        checks["keyboard_focus"] = True

        for check, key, selector in (
            ("device", "device", "#devices button"),
            ("context", "context", "#choices button"),
            ("mod", "mod", "#mods button"),
        ):
            if check == "context":
                js(page, "document.querySelector('#contextButton').click()")
            value = target[key]
            expression = (
                "button.value"
                if check == "context"
                else ("button.firstChild.textContent" if check == "mod" else "button.textContent")
            )
            clicked = js(
                page,
                f"""
                (() => {{
                  const button = [...document.querySelectorAll({json.dumps(selector)})]
                    .find(button => {expression} === {json.dumps(value)});
                  if (!button) return false;
                  button.click();
                  return true;
                }})()
            """,
            )
            require(clicked, f"Could not select {check} filter")
            require(
                rows(page) == sum(row[key] == value for row in data),
                f"Incorrect {check} filter rows",
            )
            js(page, "document.querySelector('#reset').click()")
            checks[check] = True

        reads_before = source.reads
        previous_time = js(page, "document.querySelector('#snapshotTime').textContent")
        js(page, "document.querySelector('#refresh').click()")
        ready(page)
        require(source.reads == reads_before + 1, "Refresh did not call the native bridge")
        require(
            js(page, "document.querySelector('#snapshotTime').textContent") != previous_time,
            "Refresh did not render a new timestamp",
        )
        checks["refresh"] = True

        denied_before = source.denied
        js(
            page,
            """
            window.magelight.files.read('other.json').then(
              () => window.probeDenied = false,
              () => window.probeDenied = true);
            true;
        """,
        )
        wait_until(page, "window.probeDenied === true")
        require(source.denied == denied_before + 1, "Unexpected bridge denial")
        checks["bridge_denial"] = True
        require(
            all(
                url not in permitted
                for url in ("https://example.invalid/", "file:///C:/other.json", "qrc:/other.js")
            ),
            "Resource URL policy is too broad",
        )
        kind = core.QWebEnginePage.NavigationType.NavigationTypeLinkClicked
        require(
            not page.acceptNavigationRequest(QtCore.QUrl("https://example.invalid/"), kind, True),
            "External navigation allowed",
        )
        blocked_before = requests["blocked"]
        denied_url = QtCore.QUrl.fromLocalFile(str(denied_resource)).toString()
        js(
            page,
            f"""
            (() => {{
              const script = document.createElement('script');
              script.src = {json.dumps(denied_url)};
              script.onerror = () => window.deniedResourceFailed = true;
              document.head.appendChild(script);
            }})()
            """,
        )
        wait_until(page, "window.deniedResourceFailed === true")
        require(requests["blocked"] == blocked_before + 1, "Unexpected blocked resource count")
        require(not js(page, "window.deniedResourceExecuted === true"), "Denied script executed")
        checks["url_policy"] = True
    finally:
        close_view(parts)
    reads_before = source.reads
    parts = create_view()
    try:
        ready(parts[2])
        require(source.reads == reads_before + 1, "Reopened viewer did not request fresh data")
        checks["reopen"] = True
    finally:
        close_view(parts)
    report["bridge_reads"] = source.reads
    report["bridge_denials"] = source.denied


def start_probe(
    org: "mobase.IOrganizer",
    parent: "QWidget",
    request_path: str | Path,
    init_error: str = "",
) -> None:
    """Load the explicit request, run the probe, report and return control to MO2."""
    from PyQt6.QtCore import QTimer

    try:
        request = json.loads(Path(request_path).read_text(encoding="utf-8"))
        path = Path(request["report"])
        report = {"run_id": request["run_id"], "passed": False, "checks": {}, "blockers": []}
    except Exception:
        logging.exception("Invalid WebView probe request")
        QTimer.singleShot(0, parent.close)
        return
    try:
        require(not init_error, init_error)
        actual = installed_target(org)
        require(actual == request["target"], "Unexpected installed target")
        report["target"] = actual
        folder = Path(request_path).resolve().parent
        checkpoint(folder, report, "installed target verified")
        snapshot = json.loads((folder / "snapshot.json").read_text(encoding="utf-8"))
        if request["live_scan"]:
            from keybind_manager.scanner import scan
            from keybind_manager.snapshot import capture
            from keybind_manager.vfs import OrganizerVfs
            from keybind_manager.viewer import payload

            snapshot = payload(scan(capture(OrganizerVfs(org))), "Live profile")
        report["bindings_sha256"] = hashlib.sha256(
            json.dumps(snapshot["binds"], sort_keys=True).encode("utf-8")
        ).hexdigest()
        run_webview(
            parent,
            folder,
            snapshot,
            report,
            request["runtime"],
            request.get("screenshot"),
        )
        require(all(report["checks"].get(check) for check in REQUIRED_CHECKS), "Incomplete probe")
        require(report["page_loads"] == [True, True], "Incomplete page-load evidence")
        require(not report["renderer_terminations"], "Renderer terminated during probe")
        require(not report.get("failed_view_cleanup_deferred"), "View cleanup deferred")
        report["passed"] = True
    except Exception as exc:
        logging.exception("WebView prototype failed")
        reason = str(exc) or type(exc).__name__
        if reason not in report["blockers"]:
            report["blockers"].append(reason)
    finally:
        try:
            with path.open("x", encoding="utf-8") as output:
                json.dump(report, output, indent=2, ensure_ascii=False)
        finally:
            QTimer.singleShot(0, parent.close)


def createPlugin() -> "mobase.IPluginTool":
    """Register the opt-in temporary MO2 tool, without touching production settings."""
    import mobase
    from PyQt6.QtCore import QTimer
    from PyQt6.QtGui import QIcon

    class Probe(mobase.IPluginTool):
        def init(self, organizer):
            request = os.environ.get(REQUEST_ENV)
            if request:
                init_error = ""
                try:
                    configure_renderer(json.loads(Path(request).read_text(encoding="utf-8")))
                except Exception as exc:
                    init_error = str(exc) or type(exc).__name__

                def ready(parent):
                    def refresh_complete():
                        QTimer.singleShot(
                            0, lambda: start_probe(organizer, parent, request, init_error)
                        )

                    QTimer.singleShot(0, lambda: organizer.onNextRefresh(refresh_complete, True))

                return organizer.onUserInterfaceInitialized(ready)
            return True

        def name(self):
            return TITLE

        def displayName(self):
            return TITLE

        def author(self):
            return "Local verification"

        def description(self):
            return "Opt-in WebEngine compatibility probe."

        def tooltip(self):
            return self.description()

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

    return Probe()
