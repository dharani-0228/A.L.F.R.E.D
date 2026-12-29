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

pywebview's own ``transparent=True`` window flag is *requested* here, but
on the Windows/EdgeChromium backend it reliably does nothing - the window
still paints a solid (usually white) background, which looks like a small
square card rather than a floating orb. Real alpha-blended transparency
on Windows needs layered-window support pywebview doesn't expose, so
instead this module clips the orb-sized window to a hard-edged circle
with the Win32 ``SetWindowRgn`` API (see _apply_circular_region below):
every pixel outside that circle simply isn't part of the window at all,
so the desktop shows through there regardless of whether the page's own
"transparent" background actually rendered as transparent. That's a
Windows-only trick (guarded by ``sys.platform``); on Linux/macOS the
``transparent=True`` flag is left to do the job, with the same "may
render as a solid shape instead of see-through" caveat the GTK/Qt/Cocoa
backends carry.
"""

from __future__ import annotations

import ctypes
import os
import queue
import sys
import time

from interface.desktop_ui import AlfredDesktopApp, mode_notice

_ASSETS_DIR = os.path.join(os.path.dirname(__file__), "web_assets")
_INDEX_HTML = os.path.join(_ASSETS_DIR, "alfred.html")
_WINDOW_TITLE = "ALFRED"

# The orb window is sized to exactly match what's drawn inside it (see
# #launcher-orb / .l-halo in alfred.html): no extra margin, so the Win32
# circular clip below lines up with the halo ring's own edge and leaves no
# sliver of the window's plain background visible. Sizes/margins are in
# pixels; see Api.expand_workspace / collapse_to_orb below.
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


def _is_windows():
    return sys.platform.startswith("win")


def _find_hwnd(title, attempts=40, delay=0.05):
    """Look up the native window handle by title, retrying briefly since
    this can run just after the window is created, before Windows has
    necessarily registered it yet. Windows-only; a no-op elsewhere.
    """
    if not _is_windows():
        return None
    try:
        user32 = ctypes.windll.user32
    except Exception:
        return None
    for _ in range(attempts):
        hwnd = user32.FindWindowW(None, title)
        if hwnd:
            return hwnd
        time.sleep(delay)
    return None


def _disable_corner_rounding(hwnd):
    """Windows 11 rounds every top-level window's corners by default,
    which fights with clipping the window to a circle below (visible as
    slightly flattened/rounded corners on the hard circular edge). Best
    effort only - silently does nothing on Windows 10 or if unsupported.
    """
    if not hwnd or not _is_windows():
        return
    try:
        dwmwa_window_corner_preference = 33
        dwmwcp_donotround = 1
        value = ctypes.c_int(dwmwcp_donotround)
        ctypes.windll.dwmapi.DwmSetWindowAttribute(
            hwnd, dwmwa_window_corner_preference, ctypes.byref(value), ctypes.sizeof(value)
        )
    except Exception:
        pass


def _apply_circular_region(hwnd, diameter):
    """Clip the window to a circle via Win32's SetWindowRgn, so it reads
    as a floating orb instead of a small solid-colored square - this is
    what actually fixes the "white square" look, independent of whether
    pywebview's transparent=True did anything. Pixels outside the region
    aren't part of the window at all; the system takes ownership of the
    region handle once SetWindowRgn succeeds, so it isn't freed here.
    """
    if not hwnd or not _is_windows():
        return
    try:
        region = ctypes.windll.gdi32.CreateEllipticRgn(0, 0, diameter, diameter)
        ctypes.windll.user32.SetWindowRgn(hwnd, region, True)
    except Exception:
        pass


def _clear_window_region(hwnd, width, height):
    """Undo _apply_circular_region: give the window back its normal
    rectangular shape for the full workspace view.
    """
    if not hwnd or not _is_windows():
        return
    try:
        region = ctypes.windll.gdi32.CreateRectRgn(0, 0, width, height)
        ctypes.windll.user32.SetWindowRgn(hwnd, region, True)
    except Exception:
        pass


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
        self._hwnd = None  # resolved lazily; see _resolve_hwnd

    def send_message(self, message):
        return self._backend.run(message)

    def get_system_health(self):
        from computer.system_stats import SystemStatsError, get_system_stats

        try:
            return get_system_stats()
        except SystemStatsError as error:
            return {"error": str(error)}

    def _resolve_hwnd(self):
        if self._hwnd is None:
            self._hwnd = _find_hwnd(_WINDOW_TITLE)
        return self._hwnd

    def expand_workspace(self):
        if self._window is None:
            return
        x, y, w, h = _workspace_rect(self._webview)
        # A single direct resize/move, called synchronously on whatever
        # thread pywebview invokes exposed Api methods on (not the GUI
        # thread, so this doesn't freeze the window) - a prior version
        # animated this with a burst of resize() calls from a background
        # thread, which was unreliable on the Windows WinForms/EdgeChromium
        # backend (resize calls could be silently dropped). A plain jump
        # to the final size/position is less smooth but actually works.
        try:
            self._window.resize(w, h)
            self._window.move(x, y)
        except Exception:
            pass
        _clear_window_region(self._resolve_hwnd(), w, h)

    def collapse_to_orb(self):
        if self._window is None:
            return
        x, y, w, h = _orb_rect(self._webview)
        try:
            self._window.resize(w, h)
            self._window.move(x, y)
        except Exception:
            pass
        _apply_circular_region(self._resolve_hwnd(), w)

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
            # loop is up (safe to block briefly here; this never touches
            # the GUI thread directly - window.resize/move and the Win32
            # calls below handle their own thread-safety). Wrapped in its
            # own try/except: an exception here must never be allowed to
            # silently vanish (Python's default thread excepthook would
            # print it, but only if something is still reading stderr -
            # printing explicitly here is the only way to see it in a
            # crash log too).
            try:
                print("[alfred] GUI loop started, applying orb clip...", flush=True)
                hwnd = _find_hwnd(_WINDOW_TITLE)
                api._hwnd = hwnd
                print(f"[alfred] resolved hwnd={hwnd}", flush=True)
                _disable_corner_rounding(hwnd)
                _apply_circular_region(hwnd, orb_w)
                print("[alfred] orb clip applied.", flush=True)
            except Exception:
                import traceback

                print("[alfred] error while applying orb clip:", flush=True)
                traceback.print_exc()

        webview.start(func=_on_started)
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
