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
orb drawn in the corner of it: it starts as a small, frameless,
always-on-top square pinned to the bottom-right of the screen, showing
nothing but the orb (interface/web_assets/alfred.html keeps #app hidden
while html.mode-orb is set). Clicking the orb grows that same window in
place to the full workspace size; the minimize button, Escape, or the
floating orb itself shrinks it back. See Api.expand_workspace /
collapse_to_orb below.

pywebview's ``transparent=True`` window flag relies on the installed
pywebview version actually supporting it for the EdgeChromium (WebView2)
backend used on Windows. Versions before pywebview 6.1 have a known bug
here (see pywebview's own changelog: "EdgeChromium: Fix window
transparency. Transparent windows can now react to mouse events.") -
on those older versions the window renders as a solid (usually white)
square *and* clicks inside the transparent area aren't delivered at all,
which looks exactly like "a plain square that doesn't react to clicks".
requirements-desktop.txt pins pywebview to a version that includes this
fix, so no Win32-level window-shaping workaround (SetWindowRgn, etc.)
should be needed; if a window still shows a solid background after
upgrading, that's a sign the installed pywebview/WebView2 Runtime is
still below the fixed version, not a bug in this module.
"""

from __future__ import annotations

import os
import queue
import sys

from interface.desktop_ui import AlfredDesktopApp, mode_notice

_ASSETS_DIR = os.path.join(os.path.dirname(__file__), "web_assets")
_INDEX_HTML = os.path.join(_ASSETS_DIR, "alfred.html")
_WINDOW_TITLE = "ALFRED"

# The orb window is sized to exactly match what's drawn inside it (see
# #launcher-orb / .l-halo in alfred.html): no extra margin, so the circle
# drawn by CSS fills the transparent window edge-to-edge. Sizes/margins
# are in pixels; see Api.expand_workspace / collapse_to_orb below.
_ORB_SIZE = 112
_ORB_MARGIN = 28
_WORKSPACE_WIDTH = 1600
_WORKSPACE_HEIGHT = 900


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


def _maximized_rect(webview):
    """Fill the whole primary screen. Done with the same resize()/move()
    pair everything else here uses, rather than pywebview's own
    Window.maximize() - frameless windows (this one is frameless) have a
    documented pywebview/WinForms quirk around maximize/minimize via the
    OS chrome, and resize/move is already proven reliable in this module.
    """
    screen_w, screen_h = _screen_size(webview)
    return 0, 0, screen_w, screen_h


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
        self._maximized = False  # tracks toggle_maximize()'s state

    def send_message(self, message):
        return self._backend.run(message)

    def get_system_health(self):
        from computer.system_stats import SystemStatsError, get_system_stats

        try:
            return get_system_stats()
        except SystemStatsError as error:
            return {"error": str(error)}

    def expand_workspace(self):
        # Every exposed Api method is printed on entry/exit: this is the
        # only way to tell, from the console, whether a click in the page
        # actually reached Python at all versus failing silently in JS
        # before window.pywebview.api.expand_workspace() was ever called.
        print("[alfred] expand_workspace() called from JS", flush=True)
        if self._window is None:
            print("[alfred] expand_workspace: no window reference yet, ignoring", flush=True)
            return
        x, y, w, h = _workspace_rect(self._webview)
        try:
            self._window.resize(w, h)
            self._window.move(x, y)
            print(f"[alfred] expand_workspace: resized/moved to {w}x{h} at {x},{y}", flush=True)
        except Exception:
            import traceback

            print("[alfred] expand_workspace: error resizing/moving window:", flush=True)
            traceback.print_exc()

    def collapse_to_orb(self):
        print("[alfred] collapse_to_orb() called from JS", flush=True)
        if self._window is None:
            print("[alfred] collapse_to_orb: no window reference yet, ignoring", flush=True)
            return
        x, y, w, h = _orb_rect(self._webview)
        try:
            self._window.resize(w, h)
            self._window.move(x, y)
            print(f"[alfred] collapse_to_orb: resized/moved to {w}x{h} at {x},{y}", flush=True)
        except Exception:
            import traceback

            print("[alfred] collapse_to_orb: error resizing/moving window:", flush=True)
            traceback.print_exc()

    def quit_app(self):
        print("[alfred] quit_app() called from JS", flush=True)
        if self._window is not None:
            try:
                self._window.destroy()
            except Exception:
                pass

    def minimize_window(self):
        # True OS-level minimize (to the taskbar) - distinct from
        # collapse_to_orb above, which shrinks this same window down to
        # the small floating-orb size instead of hiding it. Only wired up
        # from the workspace view (see alfred.js's minimizeWindow()).
        print("[alfred] minimize_window() called from JS", flush=True)
        if self._window is None:
            return
        try:
            self._window.minimize()
        except Exception:
            import traceback

            print("[alfred] minimize_window: error minimizing window:", flush=True)
            traceback.print_exc()

    def toggle_maximize(self):
        print("[alfred] toggle_maximize() called from JS", flush=True)
        if self._window is None:
            return
        self._maximized = not self._maximized
        x, y, w, h = _maximized_rect(self._webview) if self._maximized else _workspace_rect(self._webview)
        try:
            self._window.resize(w, h)
            self._window.move(x, y)
            print(
                f"[alfred] toggle_maximize: now {'maximized' if self._maximized else 'restored'} "
                f"({w}x{h} at {x},{y})",
                flush=True,
            )
        except Exception:
            import traceback

            print("[alfred] toggle_maximize: error resizing/moving window:", flush=True)
            traceback.print_exc()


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
        print(
            f"[alfred] creating orb window ({orb_w}x{orb_h} at {orb_x},{orb_y})...",
            flush=True,
        )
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
        print("[alfred] window object created, starting GUI loop...", flush=True)

        def _on_started():
            # Runs on a background thread pywebview spawns once the GUI
            # loop is up. Nothing platform-specific is needed here anymore
            # (see the module docstring) - this just confirms, from the
            # console, that pywebview's event loop actually came up.
            print("[alfred] GUI loop started; window should now be visible.", flush=True)

        # On Windows, force the EdgeChromium (WebView2) backend explicitly
        # instead of letting pywebview auto-detect one. The transparency
        # fix this module relies on (requirements-desktop.txt pins
        # pywebview>=6.1) is specifically an EdgeChromium fix - if
        # auto-detection ever picked a different installed backend (e.g.
        # CEF, or legacy MSHTML/IE), transparent=True could still render
        # as a solid background despite having a new-enough pywebview.
        gui = "edgechromium" if sys.platform.startswith("win") else None
        print(f"[alfred] starting GUI loop with gui={gui!r}...", flush=True)
        webview.start(func=_on_started, gui=gui)
        print("[alfred] GUI loop exited (window closed).", flush=True)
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
