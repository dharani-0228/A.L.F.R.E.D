"""Web-rendered desktop interface for ALFRED, built on pywebview."""

from __future__ import annotations

import logging
import os
import threading
import time
from datetime import datetime
from functools import wraps
from typing import Any

from core.assistant_service import respond_to_message
from core.command_processor import CommandResult, handle_command
from interface.desktop_ui import mode_notice

_ASSETS_DIR = os.path.join(os.path.dirname(__file__), "web_assets")
_INDEX_HTML = os.path.join(_ASSETS_DIR, "alfred.html")

# The native window is kept module-private. JavaScript can call the Api methods,
# but it is never given the underlying pywebview Window object.
_APP_WINDOW = None


class WebUIError(Exception):
    """Raised when the web interface can't start."""


def _serialize_window_control(method):
    """Prevent concurrent native window operations from racing each other."""
    @wraps(method)
    def wrapped(self, *args, **kwargs):
        with self._window_control_lock:
            return method(self, *args, **kwargs)
    return wrapped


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


def _screen_dimensions() -> tuple[int, int]:
    """Read the primary display dimensions, with a portable fallback."""
    if os.name == "nt":
        try:
            import ctypes
            user32 = ctypes.windll.user32
            return int(user32.GetSystemMetrics(0)), int(user32.GetSystemMetrics(1))
        except Exception:
            logging.getLogger(__name__).debug(
                "Windows display dimensions are unavailable.", exc_info=True
            )

    try:
        import tkinter as tk
        root = tk.Tk()
        root.withdraw()
        dimensions = (int(root.winfo_screenwidth()), int(root.winfo_screenheight()))
        root.destroy()
        return dimensions
    except Exception:
        logging.getLogger(__name__).debug(
            "Could not query display dimensions; using a safe fallback.",
            exc_info=True,
        )
        return 1440, 900


class _CommandBackend:
    """Session state and speaker-verified voice worker for the Web UI."""

    def __init__(self):
        self.mode = "auto"
        self.started_at = time.monotonic()
        self.activity_count = 0
        self.last_route = "AWAITING"
        self.messages: list[dict[str, Any]] = []
        self.recent_activity: list[dict[str, Any]] = []
        self.voice_enabled = False
        self.voice_state = "off"
        self.voice_error: str | None = None
        self.voice_revision = 0
        self.shutdown_requested = False
        self._message_id = 0
        self._activity_id = 0
        self._lock = threading.RLock()
        self._voice_control_lock = threading.RLock()
        self._voice_stop = threading.Event()
        self._voice_thread: threading.Thread | None = None
        self.api: Api | None = None
        self._add_message(
            "SYSTEM",
            "ALFRED interface initialised. Awaiting your command.",
            "system",
        )

    def _add_message(self, who: str, text: str, role: str) -> None:
        with self._lock:
            self._message_id += 1
            self.messages.append({
                "id": self._message_id,
                "who": str(who),
                "text": str(text),
                "role": str(role),
            })
            self.messages = self.messages[-80:]

    def _add_activity(self, label: str, detail: str, level: str = "info") -> None:
        now = datetime.now()
        safe_label = str(label)[:26]
        safe_detail = str(detail).replace("\n", " ")[:180]
        with self._lock:
            self._activity_id += 1
            if safe_label.upper() == "INPUT":
                self.activity_count += 1
            self.recent_activity.append({
                "id": self._activity_id,
                "time": now.strftime("%H:%M:%S"),
                "label": safe_label,
                "detail": safe_detail,
                "level": str(level),
            })
            self.recent_activity = self.recent_activity[-48:]

    def _set_voice_state(self, state: str) -> None:
        with self._lock:
            if self.voice_state != state:
                self.voice_state = state
                self.voice_revision += 1

    def start_voice(self) -> dict[str, str]:
        """Start hands-free listening without overlapping an exiting worker."""
        with self._voice_control_lock:
            with self._lock:
                current_thread = self._voice_thread
                if current_thread is not None and current_thread.is_alive():
                    if self.voice_enabled:
                        return {"kind": "voice", "text": "Voice listener is already active."}
                    return {
                        "kind": "error",
                        "text": "The previous voice listener is still stopping. Try again shortly.",
                    }

                stop_event = threading.Event()
                self._voice_stop = stop_event
                self.voice_enabled = True
                self.voice_state = "preparing"
                self.voice_error = None
                self.voice_revision += 1
                self._voice_thread = threading.Thread(
                    target=self._voice_loop,
                    args=(stop_event,),
                    name="ALFRED-Web-Voice",
                    daemon=True,
                )
                self._voice_thread.start()
            self._add_activity("VOICE", "Preparing speaker-verified voice listener", "info")
            return {"kind": "voice", "text": "Preparing the speaker-verified voice listener."}

    def stop_voice(self) -> dict[str, str]:
        """Stop voice capture without interrupting the UI thread."""
        with self._voice_control_lock:
            with self._lock:
                stop_event = self._voice_stop
                changed = self.voice_enabled or self.voice_state != "off"
                self.voice_enabled = False
                self.voice_state = "off"
                if changed:
                    self.voice_revision += 1
            stop_event.set()
            try:
                from interface.voice_assistant import interrupt_speech
                interrupt_speech()
            except Exception:
                logging.getLogger(__name__).debug(
                    "Could not interrupt local speech during voice shutdown.", exc_info=True
                )
            self._add_activity("VOICE", "Voice listener stopped", "info")
            return {"kind": "voice", "text": "Voice listener stopped."}

    def _voice_loop(self, stop_event: threading.Event) -> None:
        """Listen continuously, accepting only locally verified speaker audio."""

        try:
            from interface.voice_assistant import (
                VoiceInputError,
                listen_for_verified_command,
                speak,
                warmup_verified_voice,
            )

            warmup_verified_voice()
            if stop_event.is_set():
                return
            self._set_voice_state("listening")
            self._add_activity("VOICE", "Speaker verification ready; listening", "success")

            while not stop_event.is_set():
                try:
                    command = listen_for_verified_command(
                        timeout=3,
                        phrase_time_limit=12,
                        feedback=False,
                    )
                except VoiceInputError as error:
                    message = str(error).casefold()
                    if any(phrase in message for phrase in (
                        "didn't hear anything",
                        "couldn't make out the words",
                        "couldn't detect any words",
                    )):
                        continue
                    raise

                if not command or stop_event.is_set():
                    continue

                self._set_voice_state("processing")
                self._add_activity("VOICE", f"Verified command: {command}", "success")
                if self.api is None:
                    continue
                result = self.api.send_message(command)
                reply = str(result.get("text", "")).strip()
                if reply and not stop_event.is_set():
                    self._set_voice_state("speaking")
                    try:
                        speak(reply)
                    except Exception:
                        logging.getLogger(__name__).warning(
                            "Local voice reply could not be played.", exc_info=True
                        )
                if not stop_event.is_set():
                    self._set_voice_state("listening")

        except Exception as error:
            logging.getLogger(__name__).exception("Web UI voice listener failed.")
            if not stop_event.is_set():
                with self._lock:
                    self.voice_enabled = False
                    self.voice_state = "error"
                    self.voice_error = str(error)
                    self.voice_revision += 1
                self._add_activity("VOICE", str(error), "error")
                self._add_message("VOICE", str(error), "system")
        finally:
            if stop_event.is_set():
                with self._lock:
                    if self._voice_thread is threading.current_thread():
                        changed = self.voice_enabled or self.voice_state != "off"
                        self.voice_enabled = False
                        self.voice_state = "off"
                        if changed:
                            self.voice_revision += 1


class Api:
    """The object pywebview exposes to JavaScript as window.pywebview.api."""

    def __init__(self):
        self._backend = _CommandBackend()
        self._backend.api = self
        self._request_lock = threading.Lock()
        self._window_control_lock = threading.RLock()
        self._window_mode = "orb"
        self._window_scale = 1.0
        self._is_fullscreen = False
        self._is_maximized = False

    @staticmethod
    def _is_command_failure(message: str) -> bool:
        lowered = str(message).casefold()
        return any(marker in lowered for marker in (
            "not found", "failed", "could not", "couldn't",
            "unavailable", "permission denied", "error:",
        ))

    def _record_user_request(self, message: str) -> None:
        self._backend._add_message("YOU", message, "user")
        self._backend._add_activity("INPUT", message, "info")

    def _record_reply(self, text: str, route: str, *, level: str = "success") -> None:
        self._backend.last_route = str(route or "awaiting").upper()
        self._backend._add_message("ALFRED", text, "assistant")
        self._backend._add_activity("ROUTE", self._backend.last_route, level)

    def send_message(self, message: str) -> dict[str, Any]:
        """Process built-in commands or run a normal chat turn through the shared service."""
        if not isinstance(message, str) or not message.strip():
            return {"kind": "error", "text": "Please enter a message or command."}

        clean_message = message.strip()
        with self._request_lock:
            self._record_user_request(clean_message)
            try:
                command = handle_command(clean_message, self._backend.mode)
                if command is not None:
                    return self._handle_command_result(command)

                selected_route = [self._backend.mode]
                def on_route(route: str) -> None:
                    selected_route[0] = str(route)

                reply = respond_to_message(
                    clean_message,
                    self._backend.mode,
                    on_route=on_route,
                )
                text = str(getattr(reply, "text", reply))
                route = str(getattr(reply, "route", selected_route[0]))
                self._record_reply(text, route)
                return {"kind": "response", "text": text, "route": route}
            except Exception as error:
                logging.getLogger(__name__).exception("Web UI request failed.")
                text = f"{type(error).__name__}: {error}"
                self._backend.last_route = "ERROR"
                self._backend._add_message("SYSTEM", text, "system")
                self._backend._add_activity("REQUEST", text, "error")
                return {"kind": "error", "text": text}

    def _handle_command_result(self, command: CommandResult) -> dict[str, Any]:
        text = str(command.text)
        action = command.action

        if action == "mode":
            selected = str(command.value or "").casefold()
            if selected not in {"auto", "local", "cloud"}:
                return {"kind": "error", "text": "Choose Auto, Local, or Cloud mode."}
            self._backend.mode = selected
            self._record_reply(text, "control")
            return {"kind": "mode", "mode": selected, "text": text}

        if action == "voice_on":
            result = self._backend.start_voice()
            if result.get("kind") == "error":
                self._backend._add_message("SYSTEM", result["text"], "system")
                self._backend._add_activity("VOICE", result["text"], "error")
                return result
            self._record_reply(text, "control")
            return {"kind": "response", "text": text, "route": "control"}

        if action == "voice_off":
            self._backend.stop_voice()
            self._record_reply(text, "control")
            return {"kind": "response", "text": text, "route": "control"}

        if action == "exit":
            self._backend.shutdown_requested = True
            self._backend.stop_voice()
            self._record_reply(text, "control")
            return {"kind": "exit", "text": text}

        is_error = self._is_command_failure(text)
        route = "error" if is_error else "command"
        self._backend.last_route = route.upper()
        self._backend._add_message(
            "SYSTEM" if is_error else "ALFRED",
            text,
            "system" if is_error else "assistant",
        )
        self._backend._add_activity(
            "COMMAND",
            text,
            "error" if is_error else "success",
        )
        return {
            "kind": "error" if is_error else "response",
            "text": text,
            "route": route,
        }

    def set_mode(self, mode: str) -> dict[str, str]:
        selected = str(mode or "").casefold()
        if selected not in {"auto", "local", "cloud"}:
            return {
                "kind": "error",
                "text": "Choose Auto, Local, or Cloud mode.",
            }
        self._backend.mode = selected
        message = f"{selected.upper()} mode selected. {mode_notice(selected)}"
        self._backend._add_activity("ENGINE", message, "success")
        return {"kind": "mode", "mode": selected, "text": message}

    def get_runtime_status(self) -> dict[str, Any]:
        """Return a thread-safe snapshot for the live dashboard."""
        backend = self._backend
        with backend._lock:
            return {
                "mode": backend.mode,
                "uptime_seconds": max(0, time.monotonic() - backend.started_at),
                "activity_count": backend.activity_count,
                "last_route": backend.last_route,
                "messages": list(backend.messages),
                "recent_activity": list(backend.recent_activity),
                "voice_enabled": backend.voice_enabled,
                "voice_state": backend.voice_state,
                "voice_error": backend.voice_error,
                "voice_revision": backend.voice_revision,
                "shutdown_requested": backend.shutdown_requested,
                "window_mode": self._window_mode,
                "window_fullscreen": self._is_fullscreen,
                "window_maximized": self._is_maximized,
            }

    def start_voice(self) -> dict[str, Any]:
        """Start the voice listener when the Web UI first becomes ready."""
        backend = self._backend
        result = backend.start_voice()
        with backend._lock:
            result.update({
                "voice_enabled": backend.voice_enabled,
                "voice_state": backend.voice_state,
                "voice_error": backend.voice_error,
                "voice_revision": backend.voice_revision,
            })
        return result

    def toggle_voice(self) -> dict[str, Any]:
        """Toggle voice from the actual backend state, not a cached UI value."""
        backend = self._backend
        with backend._voice_control_lock:
            with backend._lock:
                enabled = backend.voice_enabled
            result = backend.stop_voice() if enabled else backend.start_voice()
            with backend._lock:
                result.update({
                    "voice_enabled": backend.voice_enabled,
                    "voice_state": backend.voice_state,
                    "voice_error": backend.voice_error,
                    "voice_revision": backend.voice_revision,
                })
            return result

    def get_system_health(self) -> dict[str, Any]:
        from computer.system_stats import SystemStatsError, get_system_stats

        try:
            return get_system_stats()
        except SystemStatsError as error:
            return {"error": str(error)}

    @_serialize_window_control
    def set_window_mode(self, mode: str) -> dict[str, Any]:
        """Resize and position the same native window for orb or workspace use."""
        global _APP_WINDOW
        selected = str(mode or "").casefold()
        if selected not in {"orb", "workspace"}:
            return {
                "kind": "error",
                "text": "Window mode must be 'orb' or 'workspace'.",
            }

        window = _APP_WINDOW
        if window is None:
            return {"kind": "error", "text": "The ALFRED window is not ready yet."}

        screen_width, screen_height = _screen_dimensions()
        if selected == "orb":
            width = height = 190
            x = max(0, screen_width - width - 34)
            y = min(90, max(0, screen_height - height))
            on_top = True
        else:
            base_width = min(1440, max(1, screen_width - 48))
            base_height = min(900, max(1, screen_height - 96))
            width = min(max(1, round(base_width * self._window_scale)), max(1, screen_width - 24))
            height = min(max(1, round(base_height * self._window_scale)), max(1, screen_height - 48))
            x = max(0, (screen_width - width) // 2)
            y = max(0, (screen_height - height) // 2)
            on_top = False

        try:
            # Resizing a fullscreen window does not reliably restore its
            # normal bounds. Leave fullscreen before switching display modes.
            # Leave any expanded native state before applying explicit bounds.
            if self._is_fullscreen:
                window.toggle_fullscreen()
                self._is_fullscreen = False
            if self._is_maximized:
                window.restore()
                self._is_maximized = False

            window.resize(int(width), int(height))
            window.move(int(x), int(y))
            window.on_top = on_top
        except Exception as error:
            return {
                "kind": "error",
                "text": f"Could not change window geometry: {type(error).__name__}: {error}",
            }

        self._window_mode = selected
        return {
            "kind": "window",
            "mode": selected,
            "width": int(width),
            "height": int(height),
            "scale": self._window_scale,
            "fullscreen": self._is_fullscreen,
            "maximized": self._is_maximized,
        }

    @_serialize_window_control
    def toggle_fullscreen(self) -> dict[str, Any]:
        """Toggle the native pywebview window between fullscreen and windowed mode."""
        global _APP_WINDOW
        window = _APP_WINDOW
        if window is None:
            return {"kind": "error", "text": "The ALFRED window is not ready yet."}
        try:
            if self._is_maximized:
                window.restore()
                self._is_maximized = False
            window.toggle_fullscreen()
            self._is_fullscreen = not self._is_fullscreen
            return {
                "kind": "window",
                "mode": "fullscreen" if self._is_fullscreen else "workspace",
                "fullscreen": self._is_fullscreen,
                "maximized": self._is_maximized,
            }
        except Exception as error:
            logging.getLogger(__name__).exception("Could not toggle ALFRED full screen.")
            return {"kind": "error", "text": f"Could not toggle full screen: {type(error).__name__}: {error}"}

    @_serialize_window_control
    def toggle_maximize(self) -> dict[str, Any]:
        """Maximize the workspace or restore its previous window dimensions."""
        global _APP_WINDOW
        window = _APP_WINDOW
        if window is None:
            return {"kind": "error", "text": "The ALFRED window is not ready yet."}
        if self._window_mode != "workspace":
            return {"kind": "error", "text": "Open the workspace before maximizing it."}

        try:
            if self._is_fullscreen:
                window.toggle_fullscreen()
                self._is_fullscreen = False

            if self._is_maximized:
                window.restore()
                self._is_maximized = False
            else:
                window.maximize()
                self._is_maximized = True

            return {
                "kind": "window",
                "mode": "maximized" if self._is_maximized else "workspace",
                "fullscreen": self._is_fullscreen,
                "maximized": self._is_maximized,
            }
        except Exception as error:
            logging.getLogger(__name__).exception("Could not toggle ALFRED maximize state.")
            return {
                "kind": "error",
                "text": f"Could not maximize or restore ALFRED: {type(error).__name__}: {error}",
            }

    @_serialize_window_control
    def minimize_window(self) -> dict[str, str]:
        """Minimize ALFRED to the Windows taskbar."""
        global _APP_WINDOW
        window = _APP_WINDOW
        if window is None:
            return {"kind": "error", "text": "The ALFRED window is not ready yet."}
        try:
            # pywebview owns the native handle and exposes a safe,
            # platform-independent minimize method.
            window.minimize()
            return {"kind": "window", "mode": "minimized"}
        except Exception as error:
            logging.getLogger(__name__).exception("Could not minimize ALFRED.")
            return {"kind": "error", "text": f"Could not minimize ALFRED: {type(error).__name__}: {error}"}

    @_serialize_window_control
    def set_window_scale(self, scale: float) -> dict[str, Any]:
        """Scale the workspace while keeping it centred and inside the display."""
        try:
            selected_scale = float(scale)
        except (TypeError, ValueError):
            return {"kind": "error", "text": "Window scale must be between 75% and 110%."}
        if not 0.75 <= selected_scale <= 1.10:
            return {"kind": "error", "text": "Window scale must be between 75% and 110%."}
        if self._window_mode != "workspace":
            return {"kind": "error", "text": "Open the workspace before resizing it."}

        global _APP_WINDOW
        window = _APP_WINDOW
        if window is None:
            return {"kind": "error", "text": "The ALFRED window is not ready yet."}

        screen_width, screen_height = _screen_dimensions()
        base_width = min(1440, max(1, screen_width - 48))
        base_height = min(900, max(1, screen_height - 96))
        width = min(
            max(1, round(base_width * selected_scale)),
            max(1, screen_width - 24),
        )
        height = min(
            max(1, round(base_height * selected_scale)),
            max(1, screen_height - 48),
        )
        x = max(0, (screen_width - width) // 2)
        y = max(0, (screen_height - height) // 2)
        try:
            if self._is_fullscreen:
                window.toggle_fullscreen()
                self._is_fullscreen = False
            if self._is_maximized:
                window.restore()
                self._is_maximized = False
            window.resize(int(width), int(height))
            window.move(int(x), int(y))
        except Exception as error:
            return {
                "kind": "error",
                "text": f"Could not resize workspace: {type(error).__name__}: {error}",
            }

        self._window_scale = selected_scale
        return {
            "kind": "window",
            "mode": "workspace",
            "width": int(width),
            "height": int(height),
            "scale": self._window_scale,
            "fullscreen": self._is_fullscreen,
            "maximized": self._is_maximized,
        }

    def close_window(self) -> dict[str, str]:
        """Stop ALFRED's voice worker and close its native application window."""
        global _APP_WINDOW
        self._backend.shutdown_requested = True
        self._backend.stop_voice()
        window = _APP_WINDOW
        if window is not None:
            try:
                window.destroy()
            except Exception as error:
                logging.getLogger(__name__).warning(
                    "Could not close pywebview window cleanly: %s", error
                )
        return {"kind": "closed"}


def launch():
    """Open ALFRED in a native-framed WebView workspace."""
    global _APP_WINDOW
    webview = _get_webview()
    api = Api()
    try:
        screen_width, screen_height = _screen_dimensions()
        orb_width = orb_height = 190
        orb_x = max(0, screen_width - orb_width - 34)
        orb_y = max(0, screen_height - orb_height - 80)
        _APP_WINDOW = webview.create_window(
            "ALFRED",
            _INDEX_HTML,
            js_api=api,
            width=orb_width,
            height=orb_height,
            x=orb_x,
            y=orb_y,
            min_size=(160, 160),
            frameless=False,
            on_top=True,
            # Keep the native OS title bar so minimize, maximize/restore,
            # and close are handled by the window manager, not duplicate HTML.
            transparent=False,
        )

        # Let pywebview choose the platform's installed native engine.
        webview.start()
    except Exception as error:
        _APP_WINDOW = None
        raise WebUIError(
            "pywebview is installed, but it couldn't start a browser window "
            f"({type(error).__name__}: {error}). This usually means the "
            "underlying browser engine is missing, not the Python package. "
            "On Linux, install a GUI backend with "
            "'python -m pip install pywebview[qt]' or 'python -m pip install "
            "pywebview[gtk]' (plus its system packages). The Tkinter interface "
            "(run_gui.py) remains available if this keeps failing."
        ) from error
