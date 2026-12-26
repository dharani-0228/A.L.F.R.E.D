"""Web-rendered desktop interface for ALFRED, built on pywebview.

Tkinter (used by interface/desktop_ui.py) can only draw flat shapes - no
blur, no glow, no real animation easing. This interface renders the same
ideas (a reactive status orb, live system-health gauges, a chat transcript)
as an HTML/CSS/JS page (interface/web_assets/alfred.html) inside a native
pywebview window, so the effects that Tkinter can't do - soft glow via
CSS filters, smooth animated rings, pulsing states - are real here.

pywebview is an optional dependency (see requirements-desktop.txt), loaded
lazily so importing this module never fails just because it isn't
installed yet. The command-handling logic itself is not duplicated: it
reuses AlfredDesktopApp._handle_command from interface/desktop_ui.py,
which only touches ``self.messages`` (a queue), so a minimal stand-in
object is enough to call it without building a full Tkinter app.
"""

from __future__ import annotations

import os
import queue

from interface.desktop_ui import AlfredDesktopApp, mode_notice

_ASSETS_DIR = os.path.join(os.path.dirname(__file__), "web_assets")
_INDEX_HTML = os.path.join(_ASSETS_DIR, "alfred.html")


class WebUIError(Exception):
    """Raised when the web interface can't start."""


def _get_webview():
    """Load the optional pywebview dependency only when needed."""
    try:
        import webview
    except ImportError as error:
        raise WebUIError(
            "The web interface is not installed. Install it with: "
            "python -m pip install -r requirements-desktop.txt"
        ) from error
    return webview


class _CommandBackend:
    """Minimal stand-in for AlfredDesktopApp, just enough to run
    ``_handle_command`` and ``ask_ai`` without any Tkinter widgets.
    """

    def __init__(self):
        self.messages = queue.Queue()
        self.mode = "auto"

    def run(self, message):
        """Process one message the same way the desktop UI does.

        Returns a dict with a "kind" ("mode" / "response" / "error") and a
        "text" field, plus a "mode" field when the kind is "mode".
        """
        try:
            response = AlfredDesktopApp._handle_command(self, message, self.mode)
            if response is None:
                from ai_engine.ai_router import ask_ai

                response = ask_ai(message, model=self.mode)

            # _handle_command signals a mode change by pushing onto the
            # queue instead of returning a value directly (it mirrors the
            # Tkinter version's background-thread + queue design).
            if not self.messages.empty():
                kind, payload = self.messages.get_nowait()
                if kind == "mode":
                    self.mode = payload
                    return {
                        "kind": "mode",
                        "mode": self.mode,
                        "text": f"{self.mode.upper()} mode selected. {mode_notice(self.mode)}",
                    }

            return {"kind": "response", "text": str(response)}
        except Exception as error:  # noqa: BLE001 - surfaced to the user, not swallowed
            return {"kind": "error", "text": f"{type(error).__name__}: {error}"}


class Api:
    """The object pywebview exposes to JavaScript as ``window.pywebview.api``."""

    def __init__(self):
        self._backend = _CommandBackend()

    def send_message(self, message):
        return self._backend.run(message)

    def get_system_health(self):
        from computer.system_stats import SystemStatsError, get_system_stats

        try:
            return get_system_stats()
        except SystemStatsError as error:
            return {"error": str(error)}


def launch():
    """Open ALFRED's web-rendered desktop window.

    pywebview itself being importable isn't enough - it also needs a real
    OS browser engine to render into, and that part isn't installed by pip:
    Windows needs the Edge WebView2 Runtime (present on most modern Windows
    11 machines, but not guaranteed on Windows 10), and Linux needs a GTK
    or Qt webview backend (`pip install pywebview[gtk]` or `pywebview[qt]`).
    When that engine is missing, pywebview tends to fail with a low-level
    error (a missing WebView2Loader.dll, a GI/Gtk import error, etc.)
    instead of a clear message, so that failure is caught here and turned
    into one.
    """
    webview = _get_webview()
    api = Api()
    try:
        webview.create_window(
            "ALFRED",
            _INDEX_HTML,
            js_api=api,
            width=1600,
            height=900,
            min_size=(1100, 680),
            background_color="#060a10",
        )
        webview.start()
    except Exception as error:
        raise WebUIError(
            "pywebview is installed, but it couldn't start a browser window "
            f"({type(error).__name__}: {error}). This usually means the "
            "underlying browser engine is missing, not the Python package: "
            "on Windows, install the Microsoft Edge WebView2 Runtime "
            "(https://developer.microsoft.com/microsoft-edge/webview2/); "
            "on Linux, install a GUI backend with "
            "'python -m pip install pywebview[qt]' or 'pywebview[gtk]' "
            "(plus its system packages, e.g. "
            "'sudo apt install python3-gi gir1.2-webkit2-4.1' for GTK). "
            "The Tkinter interface (run_gui.py) remains available if this "
            "keeps failing."
        ) from error
