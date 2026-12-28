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

The native window itself is a real floating orb, not a workspace with an
orb drawn in the corner of it: it starts as a small (132x132), frameless,
transparent, always-on-top square pinned to the bottom-right of the
screen, showing nothing but the orb (interface/web_assets/alfred.html
keeps #app hidden while html.mode-orb is set). Clicking the orb grows
that same window in place to the full workspace size; the minimize
button, Escape, or the floating orb itself shrinks it back. See
Api.expand_workspace / collapse_to_orb below.

frameless + transparent + on_top + programmatic resize/move is the part
of pywebview most likely to behave differently per OS/backend (Windows
EdgeChromium, Linux GTK/Qt, macOS Cocoa) - true alpha transparency in
particular isn't guaranteed everywhere (e.g. some Linux window managers
without a compositor render it as solid black instead of see-through).
If the floating orb looks like a small solid square instead of a
transparent circle on your system, that's this limitation, not a bug in
the orb's CSS; the window still works, just without the see-through
background.
"""

from __future__ import annotations

import os
import queue
import threading
import time

from interface.desktop_ui import AlfredDesktopApp, mode_notice

_ASSETS_DIR = os.path.join(os.path.dirname(__file__), "web_assets")
_INDEX_HTML = os.path.join(_ASSETS_DIR, "alfred.html")

# The window starts as a small transparent, frameless, always-on-top
# square holding only the floating orb (interface/web_assets/alfred.html
# renders nothing else while html.mode-orb is set), then grows into the
# full workspace in place when the person clicks it. Sizes/margins are in
# pixels; see Api.expand_workspace / collapse_to_orb below.
_ORB_SIZE = 132
_ORB_MARGIN = 28
_WORKSPACE_WIDTH = 1600
_WORKSPACE_HEIGHT = 900
_ANIMATION_STEPS = 14
_ANIMATION_INTERVAL = 0.014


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


def _screen_size(webview):
    """Best-effort primary screen size, used to place/size the window.

    Falls back to a common 1080p size if pywebview can't report screens
    yet (depends on the installed backend/version) - worst case the orb
    ends up a bit off from the true bottom-right corner, never missing.
    """
    try:
        screens = webview.screens
        if screens:
            return screens[0].width, screens[0].height
    except Exception:
        pass
    return 1920, 1080


def _orb_rect(webview):
    screen_w, screen_h = _screen_size(webview)
    x = max(0, screen_w - _ORB_SIZE - _ORB_MARGIN)
    y = max(0, screen_h - _ORB_SIZE - _ORB_MARGIN)
    return x, y, _ORB_SIZE, _ORB_SIZE


def _workspace_rect(webview):
    screen_w, screen_h = _screen_size(webview)
    x = max(0, (screen_w - _WORKSPACE_WIDTH) // 2)
    y = max(0, (screen_h - _WORKSPACE_HEIGHT) // 2)
    return x, y, _WORKSPACE_WIDTH, _WORKSPACE_HEIGHT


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

    def __init__(self, webview_module=None):
        self._backend = _CommandBackend()
        self._webview = webview_module
        # Leading underscore matters here, not just style: pywebview's
        # js_api bridge introspects every *public* attribute on this object
        # looking for exposed methods, and recurses into anything that
        # isn't a routine/module/primitive. A public `self.window` pointing
        # at the real native Window gets walked into as well, and on the
        # EdgeChromium backend that recursion hits an internal .NET
        # Rectangle whose equality operator can't compare against an
        # arbitrary Python object, crashing generate_js_object() before the
        # window even opens (TypeError: No method matches given arguments
        # for Rectangle.op_Equality). Keeping it private skips that walk.
        self._window = None  # set by launch(), once the window exists
        self._animating = False

    def send_message(self, message):
        return self._backend.run(message)

    def get_system_health(self):
        from computer.system_stats import SystemStatsError, get_system_stats

        try:
            return get_system_stats()
        except SystemStatsError as error:
            return {"error": str(error)}

    def _animate_window(self, start_rect, end_rect):
        """Step the native window from start_rect to end_rect over a short
        burst of resize/move calls, so expanding/collapsing the floating
        orb reads as a smooth grow/shrink rather than an instant snap.

        pywebview calls exposed Api methods on a worker thread (not the
        GUI thread), so the short sleeps here don't freeze the window -
        but window.resize/window.move support varies by platform backend
        (Windows/EdgeChromium, GTK, Qt, Cocoa), so any failure just falls
        back to a single jump to the final size instead of crashing.
        """
        if self._window is None:
            return
        self._animating = True
        sx, sy, sw, sh = start_rect
        ex, ey, ew, eh = end_rect
        try:
            for step in range(1, _ANIMATION_STEPS + 1):
                t = step / _ANIMATION_STEPS
                t = 1 - (1 - t) ** 2  # ease-out: settle instead of stopping abruptly
                self._window.resize(round(sw + (ew - sw) * t), round(sh + (eh - sh) * t))
                self._window.move(round(sx + (ex - sx) * t), round(sy + (ey - sy) * t))
                time.sleep(_ANIMATION_INTERVAL)
        except Exception:
            try:
                self._window.resize(ew, eh)
                self._window.move(ex, ey)
            except Exception:
                pass
        finally:
            self._animating = False

    def expand_workspace(self):
        if self._window is None or self._animating:
            return
        threading.Thread(
            target=self._animate_window,
            args=(_orb_rect(self._webview), _workspace_rect(self._webview)),
            daemon=True,
        ).start()

    def collapse_to_orb(self):
        if self._window is None or self._animating:
            return
        threading.Thread(
            target=self._animate_window,
            args=(_workspace_rect(self._webview), _orb_rect(self._webview)),
            daemon=True,
        ).start()

    def quit_app(self):
        if self._window is not None:
            try:
                self._window.destroy()
            except Exception:
                pass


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
    api = Api(webview)
    orb_x, orb_y, orb_w, orb_h = _orb_rect(webview)
    try:
        window = webview.create_window(
            "ALFRED",
            _INDEX_HTML,
            js_api=api,
            width=orb_w,
            height=orb_h,
            x=orb_x,
            y=orb_y,
            min_size=(orb_w, orb_h),
            frameless=True,
            easy_drag=False,
            on_top=True,
            transparent=True,
        )
        api._window = window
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
