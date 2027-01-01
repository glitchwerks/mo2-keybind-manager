"""MO2-owned, local-only shared viewer and asynchronous WebChannel transport."""

from __future__ import annotations

import json
import logging
import shutil
from collections.abc import Callable
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from PyQt6.QtCore import QObject, QTimer, QUrl, pyqtSignal, pyqtSlot
from PyQt6.QtWebChannel import QWebChannel
from PyQt6.QtWidgets import QVBoxLayout, QWidget

from ..projection_host import HostRequestError
from . import web_diagnostics
from .web_runtime import Runtime

LOG = logging.getLogger(__name__)
PAGE_FILES = (
    "unified.css",
    "projection-contract.js",
    "browse-model.js",
    "unified.js",
    "mo2-adapter.js",
)
FONTS = ("BarlowSemiCondensed-Medium.ttf", "Cinzel-Medium.ttf")
_CSP = (
    '<meta http-equiv="Content-Security-Policy" content="default-src \'none\'; '
    "script-src 'self' file: qrc:; style-src 'self' file:; font-src 'self' file:; "
    "img-src 'self' file:; connect-src 'none'; frame-src 'none'; "
    "object-src 'none'; base-uri 'none'; form-action 'none'\">"
)
_FAILED_HOSTS: list[WebHost] = []
_MAX_MESSAGE_LENGTH = 256 * 1024
_MAX_PENDING = 64


def prepare_page(assets: Path, page: Path) -> tuple[str, ...]:
    """Copy exact packaged shared assets and add only the local desktop bootstrap."""
    for name in PAGE_FILES:
        shutil.copyfile(assets / "viewer" / name, page / name)
    (page / "fonts").mkdir()
    for name in FONTS:
        shutil.copyfile(assets / "fonts" / name, page / "fonts" / name)
    source = (assets / "viewer" / "unified.html").read_text(encoding="utf-8")
    anchor = '<script src="unified.js"></script>'
    if source.count("<head>") != 1 or source.count(anchor) != 1:
        raise ValueError("Unexpected canonical shared viewer document")
    source = source.replace("<head>", "<head>\n" + _CSP, 1)
    source = source.replace(
        anchor,
        anchor
        + '\n<script src="qrc:///qtwebchannel/qwebchannel.js"></script>\n'
        + '<script src="mo2-adapter.js"></script>',
        1,
    )
    (page / "index.html").write_text(source, encoding="utf-8")
    return ("index.html", *PAGE_FILES, *(f"fonts/{name}" for name in FONTS))


class Bridge(QObject):
    """Narrow JSON transport. Native controller owns all command validation."""

    published = pyqtSignal(str)
    replied = pyqtSignal(str)
    connected = pyqtSignal()

    def __init__(self, dispatch: Callable[[dict], dict | None], parent=None, *, host_id=None):
        super().__init__(parent)
        self._dispatch = dispatch
        self._host_id = host_id
        self._ready = False
        self._closed = False
        self._pending: set[str] = set()
        self._last: dict | None = None

    @pyqtSlot()
    def ready(self) -> None:
        if self._ready or self._closed:
            return
        self._ready = True
        if self._last is not None:
            self.publish(self._last)
            self._last = None
        self.connected.emit()

    @pyqtSlot(str)
    def dispatch(self, message: str) -> None:
        if self._closed or not self._ready or len(message) > _MAX_MESSAGE_LENGTH:
            return
        try:
            request = json.loads(message)
        except (ValueError, RecursionError):
            return
        if not isinstance(request, dict):
            return
        request_id = request.get("requestId")
        if (
            not isinstance(request_id, str)
            or not request_id.strip()
            or len(request_id) > 128
            or request_id in self._pending
        ):
            return
        if len(self._pending) >= _MAX_PENDING:
            self._emit_reply(request_id, None, "Too many outstanding desktop requests.")
            return
        self._pending.add(request_id)
        QTimer.singleShot(0, lambda: self._deliver(request_id, request))

    def _deliver(self, request_id: str, request: dict) -> None:
        # Native actions can open modal dialogs. Return from the WebChannel
        # slot before running any nested Qt event loop or MO2 snapshot capture.
        if self._closed or request_id not in self._pending:
            return
        try:
            result = self._dispatch(request)
            if result is not None:
                self.reply(request_id, result=result)
        except HostRequestError as exc:
            self.reply(request_id, error=str(exc))
        except Exception as exc:  # noqa: BLE001 - never raise into the Qt event loop
            web_diagnostics.record_exception("bridge.request_failed", exc, host=self._host_id)
            LOG.exception("Shared viewer desktop request failed")
            self.reply(request_id, error="Desktop action failed.")

    def _emit_reply(self, request_id: str, result: dict | None, error: str) -> None:
        try:
            message = json.dumps(
                {"requestId": request_id, "result": result, "error": error}, ensure_ascii=True
            )
        except (ValueError, TypeError, RecursionError):
            message = json.dumps(
                {"requestId": request_id, "result": None, "error": "Invalid desktop response."}
            )
        self.replied.emit(message)

    def reply(self, request_id: str, result: dict | None = None, error: str = "") -> None:
        if self._closed or request_id not in self._pending:
            return
        self._pending.remove(request_id)
        self._emit_reply(request_id, result, error)

    def publish(self, envelope: dict) -> None:
        if self._closed:
            return
        if self._ready:
            self.published.emit(json.dumps(envelope, ensure_ascii=True))
        else:
            self._last = envelope

    def shutdown(self) -> None:
        self._closed = True
        self._pending.clear()
        self._last = None
        self._dispatch = lambda _: None


class WebHost(QWidget):
    """A fresh off-the-record local renderer per modeless dialog instance."""

    ready = pyqtSignal()
    failed = pyqtSignal(str)

    def __init__(self, runtime: Runtime, dispatch: Callable[[dict], dict | None], parent=None):
        super().__init__(parent)
        self._diagnostic_id = uuid4().hex
        self._renderer_pid = 0
        web_diagnostics.record("webhost.constructing", host=self._diagnostic_id)
        core, widgets = runtime.core, runtime.widgets
        self._closed = False
        self._failed = False
        self._ready = False
        self._temp = TemporaryDirectory(prefix="KeybindManager-Web-")
        folder = Path(self._temp.name)
        assets = Path(__file__).resolve().parents[1] / "assets"
        files = prepare_page(assets, folder)
        entry = QUrl.fromLocalFile(str(folder / "index.html"))
        allowed = frozenset(QUrl.fromLocalFile(str(folder / name)).toString() for name in files)
        allowed |= {"qrc:///qtwebchannel/qwebchannel.js", "qrc:/qtwebchannel/qwebchannel.js"}

        class Interceptor(core.QWebEngineUrlRequestInterceptor):
            def interceptRequest(self, info):
                if info.requestUrl().toString() not in allowed:
                    info.block(True)

        class Page(core.QWebEnginePage):
            def acceptNavigationRequest(self, url, _kind, main_frame):
                return main_frame and url == entry

            def createWindow(self, _kind):
                return None

            def javaScriptConsoleMessage(self, level, message, line, _source):
                LOG.debug("Shared viewer JavaScript %s at %s: %s", level, line, message)

        # The profile outlives its page and is disposed only after page destruction.
        self.profile = core.QWebEngineProfile()
        self.view = widgets.QWebEngineView(self)
        self.page = Page(self.profile, self.view)
        self.view.setPage(self.page)
        self.interceptor = Interceptor(self.profile)
        self.profile.setUrlRequestInterceptor(self.interceptor)
        self.profile.downloadRequested.connect(lambda download: download.cancel())
        settings = self.page.settings()
        attributes = core.QWebEngineSettings.WebAttribute
        for attribute in (
            attributes.LocalContentCanAccessRemoteUrls,
            attributes.JavascriptCanOpenWindows,
            attributes.JavascriptCanAccessClipboard,
            attributes.JavascriptCanPaste,
        ):
            settings.setAttribute(attribute, False)
        self.bridge = Bridge(dispatch, self.page, host_id=self._diagnostic_id)
        self.channel = QWebChannel(self.page)
        self.channel.registerObject("host", self.bridge)
        self.page.setWebChannel(self.channel)
        self.bridge.connected.connect(self._connected)
        self.page.loadFinished.connect(self._loaded)
        self.page.renderProcessTerminated.connect(self._terminated)
        pid_changed = getattr(self.page, "renderProcessPidChanged", None)
        if pid_changed is not None:
            pid_changed.connect(self._pid_changed)
        self._timeout = QTimer(self)
        self._timeout.setSingleShot(True)
        self._timeout.timeout.connect(lambda: self._failure("Shared viewer did not become ready."))

        # Capture the profile/temp independently of the QWidget Python wrapper.
        profile, temp, host_id = self.profile, self._temp, self._diagnostic_id

        def dispose_profile(_object=None):
            web_diagnostics.record("webhost.profile_destroyed", host=host_id)
            try:
                temp.cleanup()
                web_diagnostics.record("webhost.temporary_assets_cleaned", host=host_id)
            except OSError as exc:
                web_diagnostics.record_exception("webhost.cleanup_failed", exc, host=host_id)
                LOG.warning("Cannot clean shared viewer temporary assets", exc_info=True)

        def dispose_page(_object=None):
            web_diagnostics.record("webhost.page_destroyed", host=host_id)
            try:
                profile.deleteLater()
            except RuntimeError as exc:
                web_diagnostics.record_exception(
                    "webhost.profile_disposal_failed", exc, host=host_id
                )
                raise

        profile.destroyed.connect(dispose_profile)
        self.page.destroyed.connect(dispose_page)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.view)
        self._timeout.start(30000)
        web_diagnostics.record("webhost.constructed", host=self._diagnostic_id)
        self.view.load(entry)

    def _connected(self) -> None:
        if self._closed or self._failed or self._ready:
            return
        self._ready = True
        self._timeout.stop()
        web_diagnostics.record(
            "webhost.ready", host=self._diagnostic_id, renderer_pid=self._renderer_pid
        )
        self.ready.emit()

    def _loaded(self, ok: bool) -> None:
        web_diagnostics.record(
            "webhost.load_finished",
            host=self._diagnostic_id,
            ok=ok,
            renderer_pid=self._renderer_pid,
        )
        if not ok:
            self._failure("Shared viewer page could not be loaded.")

    def _pid_changed(self, pid: int) -> None:
        self._renderer_pid = pid
        web_diagnostics.record(
            "webhost.renderer_pid_changed", host=self._diagnostic_id, renderer_pid=pid
        )

    def _terminated(self, status, code: int) -> None:
        web_diagnostics.record(
            "webhost.renderer_terminated",
            host=self._diagnostic_id,
            renderer_pid=self._renderer_pid,
            status=getattr(status, "name", str(status)),
            code=code,
        )
        self._failure(f"Shared viewer renderer exited ({code}).")

    def _failure(self, message: str) -> None:
        if self._closed or self._failed:
            return
        self._failed = True
        self.bridge.shutdown()
        self._timeout.stop()
        web_diagnostics.record(
            "webhost.failed",
            host=self._diagnostic_id,
            reason=message,
            renderer_pid=self._renderer_pid,
        )
        LOG.warning("%s", message)
        self.failed.emit(message)

    def reply(self, request_id: str, result: dict | None = None, error: str = "") -> None:
        self.bridge.reply(request_id, result=result, error=error)

    def publish(self, envelope: dict) -> None:
        self.bridge.publish(envelope)

    def shutdown(self) -> None:
        """Invalidate requests before disposal; defer failed-renderer teardown."""
        if self._closed:
            return
        self._closed = True
        web_diagnostics.record(
            "webhost.shutting_down",
            host=self._diagnostic_id,
            failed=self._failed,
            renderer_pid=self._renderer_pid,
        )
        self._timeout.stop()
        self.bridge.shutdown()
        if self._failed:
            # The qualified probe observed crashes on synchronous failed-view teardown.
            # Keep the failed renderer isolated and inert until application shutdown.
            self.hide()
            self.setParent(None)
            _FAILED_HOSTS.append(self)
            web_diagnostics.record("webhost.shutdown_deferred", host=self._diagnostic_id)
            return
        try:
            self.view.stop()
            self.page.setWebChannel(None)
        except RuntimeError as exc:
            web_diagnostics.record_exception(
                "webhost.shutdown_failed", exc, host=self._diagnostic_id
            )
            raise
        web_diagnostics.record("webhost.shutdown_complete", host=self._diagnostic_id)

    def closeEvent(self, event) -> None:
        self.shutdown()
        super().closeEvent(event)
