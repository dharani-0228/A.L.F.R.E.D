"""Reactive pywebview interface for ALFRED.

The browser layer owns presentation; the backend reuses ALFRED's shared
command processor and privacy-aware assistant service. Runtime telemetry,
session activity, and voice state are reported from live backend data.
"""
from __future__ import annotations

import datetime
import logging
import os
import threading
import time
from collections import deque
from typing import Any

from core.assistant_service import respond_to_message
from core.command_processor import handle_command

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


def _command_needs_attention(text: str) -> bool:
    """Identify actionable failures and missing-input replies from built-in commands."""
    lowered = str(text or "").casefold()
    markers = (
        " failed (",
        "not found",
        "couldn't find",
        "could not find",
        "not installed",
        "please specify",
        "please provide",
        "tell me which",
        "enter the name",
        "no matching",
        "couldn't inspect",
        "could not inspect",
        "couldn't read",
    )
    return any(marker in lowered for marker in markers)


def _mode_notice(mode: str) -> str:
    """Explain the selected routing mode without importing the Tkinter UI."""
    if mode == "cloud":
        return (
            "Cloud mode sends prompts to Groq. Avoid passwords, API keys, "
            "and sensitive information."
        )
    if mode == "auto":
        return (
            "Auto mode routes requests by task and privacy signals. "
            "Privacy detection is heuristic, not a guarantee."
        )
    return "Local mode uses NVIDIA Nemotron through Ollama on this computer."


class _CommandBackend:
    """Thread-safe command, chat, telemetry, and verified-voice backend."""

    def __init__(self):
        self.mode = "auto"
        self._lock = threading.RLock()
        self._started_at = time.monotonic()
        self._request_count = 0
        self._last_route = "AWAITING REQUEST"
        self._last_command = "No requests yet"
        self._activity_id = 0
        self._message_id = 0
        self._activity = deque(maxlen=24)
        self._messages = deque(maxlen=60)
        self._voice_enabled = False
        self._voice_state = "off"
        self._voice_error = None
        self._voice_stop = threading.Event()
        self._voice_thread = None
        self._voice_request_busy = False
        self._speech_active = False
        self._pending_voice_command = None
        self._shutdown_requested = False
        self._add_activity("SYSTEM", "Web interface initialised", "info")

    def _add_activity(self, label: str, detail: str, level: str = "info") -> None:
        with self._lock:
            self._activity_id += 1
            self._activity.append({
                "id": self._activity_id,
                "time": datetime.datetime.now().strftime("%H:%M:%S"),
                "label": str(label)[:48],
                "detail": str(detail)[:180],
                "level": level,
            })

    def _add_message(self, who: str, message: str, role: str) -> None:
        with self._lock:
            self._message_id += 1
            self._messages.append({
                "id": self._message_id,
                "who": who,
                "text": str(message),
                "role": role,
            })

    def _set_route(self, route: str) -> None:
        selected = str(route or "unknown").upper()
        with self._lock:
            self._last_route = selected

    def _finish(self, text: str, route: str, *, kind: str = "response") -> dict:
        self._set_route(route)
        self._add_message("ALFRED", text, "assistant" if kind != "error" else "system")
        self._add_activity(
            route.upper(),
            "Response delivered" if kind != "error" else "Request failed",
            "error" if kind == "error" else "success",
        )
        return {"kind": kind, "text": str(text), "route": route}

    def run(self, message: str, source: str = "keyboard") -> dict:
        """Run one command or chat turn through ALFRED's shared services."""
        if not isinstance(message, str) or not message.strip():
            return {"kind": "error", "text": "Please enter a command or message."}

        message = message.strip()
        with self._lock:
            self._request_count += 1
            self._last_command = message
        self._add_message("YOU" if source != "voice" else "YOU · VOICE", message, "user")
        self._add_activity("INPUT", message, "info")

        try:
            command = handle_command(message, self.mode)
            if command is not None:
                if command.action == "mode":
                    selected = command.value or "auto"
                    with self._lock:
                        self.mode = selected
                    self._set_route("CONTROL")
                    self._add_activity("AI MODE", selected.upper(), "success")
                    text = (
                        f"{selected.upper()} mode selected. "
                        f"{_mode_notice(selected)}"
                    )
                    return self._finish(text, "control", kind="mode") | {
                        "mode": selected
                    }

                if command.action == "voice_on":
                    voice_result = self.start_voice()
                    return self._finish(
                        voice_result.get("text", "Voice mode requested."),
                        "voice",
                        kind=voice_result.get("kind", "response"),
                    )
                if command.action == "voice_off":
                    self.stop_voice()
                    return self._finish(
                        "Voice mode deactivated.", "control"
                    )
                if command.action == "exit":
                    self.stop_voice()
                    with self._lock:
                        self._shutdown_requested = True
                    return self._finish(command.text or "Goodbye.", "control", kind="exit")

                attention = _command_needs_attention(command.text)
                return self._finish(
                    command.text,
                    "command",
                    kind="error" if attention else "response",
                )

            reply = respond_to_message(
                message,
                self.mode,
                on_route=self._set_route,
            )
            return self._finish(reply.text, reply.route)
        except Exception as error:  # surfaced to the UI and retained in the app log
            logging.getLogger(__name__).exception("Web UI request failed")
            return self._finish(
                f"{type(error).__name__}: {error}",
                "error",
                kind="error",
            )

    def set_mode(self, mode: str) -> dict:
        """Set the selected engine from the dashboard's mode switch."""
        selected = str(mode or "").casefold().strip()
        if selected not in {"auto", "local", "cloud"}:
            return {"kind": "error", "text": "Choose Auto, Local, or Cloud mode."}
        with self._lock:
            self.mode = selected
        self._set_route("CONTROL")
        self._add_activity("AI MODE", selected.upper(), "success")
        return {
            "kind": "mode",
            "mode": selected,
            "text": f"{selected.upper()} mode selected. {_mode_notice(selected)}",
        }

    def start_voice(self) -> dict:
        """Start the local speaker-verified listener used by the native UI."""
        with self._lock:
            current = self._voice_thread
            if self._voice_enabled and current is not None and current.is_alive():
                return {"kind": "response", "text": "Voice mode is already active."}

        try:
            from interface.voice_assistant import voice_profile_is_ready
            ready = voice_profile_is_ready()
        except Exception as error:
            return self._finish(
                f"Voice protection could not be checked: {error}",
                "voice",
                kind="error",
            )

        if not ready:
            message = (
                "Voice protection is not enrolled. Run "
                "'python voice_test.py --enroll-voice' in the ALFRED folder, "
                "then restart voice mode."
            )
            self._add_activity("VOICE SETUP", "Speaker enrollment required", "warning")
            return {"kind": "error", "text": message}

        stop_event = threading.Event()
        with self._lock:
            self._voice_stop = stop_event
            self._voice_enabled = True
            self._voice_state = "preparing"
            self._voice_error = None
            self._voice_request_busy = False
            self._speech_active = False
            self._pending_voice_command = None
            self._voice_thread = threading.Thread(
                target=self._voice_loop,
                args=(stop_event,),
                name="ALFRED-Web-Voice",
                daemon=True,
            )
            worker = self._voice_thread
        worker.start()
        self._add_activity("VOICE", "Preparing local speaker verification", "info")
        return {
            "kind": "response",
            "text": (
                "Voice protection is preparing locally. "
                "I will listen once calibration is ready."
            ),
        }

    def stop_voice(self) -> dict:
        """Stop the listener and interrupt local speech without blocking the UI."""
        with self._lock:
            was_enabled = self._voice_enabled
            was_speaking = self._speech_active
            self._voice_enabled = False
            self._voice_state = "off"
            self._voice_stop.set()
        if was_speaking:
            try:
                from interface.voice_assistant import interrupt_speech
                interrupt_speech()
            except Exception:
                logging.getLogger(__name__).debug(
                    "Could not interrupt local speech during voice shutdown.",
                    exc_info=True,
                )
        if was_enabled:
            self._add_activity("VOICE", "Speaker-verified listening stopped", "info")
        return {"kind": "response", "text": "Voice mode deactivated."}

    def _voice_loop(self, stop_event: threading.Event) -> None:
        """Listen continuously; run requests separately so speech can be interrupted."""
        try:
            from interface.voice_assistant import (
                VoiceInputError,
                listen_for_verified_command,
                warmup_verified_voice,
            )

            model_info = warmup_verified_voice()
            self._add_activity(
                "VOICE READY",
                f"Local speaker verification active · {model_info.get('device', 'device')}",
                "success",
            )
            failures = 0
            while not stop_event.is_set():
                with self._lock:
                    during_speech = self._speech_active
                    processing_request = self._voice_request_busy and not during_speech
                    if during_speech:
                        self._voice_state = "speaking"
                    elif processing_request:
                        self._voice_state = "processing"
                    else:
                        self._voice_state = "listening"
                try:
                    phrase = listen_for_verified_command(
                        timeout=0.8 if during_speech else 3.0,
                        phrase_time_limit=6.0 if during_speech else 12.0,
                        feedback=False,
                    )
                    failures = 0
                except VoiceInputError as error:
                    if stop_event.is_set():
                        break
                    detail = str(error).casefold()
                    if any(
                        item in detail
                        for item in (
                            "didn't hear anything",
                            "couldn't make out",
                            "couldn't detect any words",
                        )
                    ):
                        continue
                    failures += 1
                    if failures >= 3:
                        raise
                    stop_event.wait(0.25)
                    continue

                if not phrase or stop_event.is_set():
                    continue

                start_worker = False
                interrupt_reply = False
                with self._lock:
                    if self._voice_request_busy:
                        if self._speech_active:
                            self._pending_voice_command = str(phrase)
                            interrupt_reply = True
                    else:
                        self._voice_request_busy = True
                        start_worker = True

                if interrupt_reply:
                    try:
                        from interface.voice_assistant import interrupt_speech
                        interrupt_speech()
                    except Exception:
                        logging.getLogger(__name__).exception(
                            "Could not interrupt the current local speech reply"
                        )
                    self._add_activity(
                        "VOICE BARGE-IN",
                        "Interrupting the reply for a new verified command",
                        "info",
                    )
                elif start_worker:
                    threading.Thread(
                        target=self._process_voice_request,
                        args=(str(phrase), stop_event),
                        name="ALFRED-Web-Voice-Command",
                        daemon=True,
                    ).start()
                else:
                    self._add_activity(
                        "VOICE",
                        "A phrase was skipped while ALFRED was processing",
                        "warning",
                    )
        except Exception as error:
            logging.getLogger(__name__).exception("Web UI voice listener stopped")
            with self._lock:
                self._voice_error = f"{type(error).__name__}: {error}"
            self._add_activity("VOICE FAULT", str(error), "error")
        finally:
            with self._lock:
                self._voice_enabled = False
                self._voice_state = "off"
                self._voice_request_busy = False
                self._speech_active = False
                self._pending_voice_command = None
            self._add_activity("VOICE", "Listener is offline", "info")

    def _process_voice_request(
        self,
        phrase: str,
        stop_event: threading.Event,
    ) -> None:
        """Process a verified phrase and allow another verified phrase to barge in."""
        current = phrase
        try:
            from interface.voice_assistant import speak

            while current and not stop_event.is_set():
                with self._lock:
                    self._voice_state = "processing"
                    self._speech_active = False
                result = self.run(current, source="voice")
                if result.get("kind") == "exit":
                    break
                if stop_event.is_set() or not self._voice_enabled:
                    break

                response = result.get("text", "")
                if response:
                    with self._lock:
                        self._speech_active = True
                        self._voice_state = "speaking"
                    try:
                        speak(str(response))
                    except Exception as error:
                        logging.getLogger(__name__).exception(
                            "Web UI local speech output failed"
                        )
                        self._add_activity("VOICE OUTPUT", str(error), "warning")
                    finally:
                        with self._lock:
                            self._speech_active = False

                with self._lock:
                    current = self._pending_voice_command
                    self._pending_voice_command = None
                    if not current:
                        self._voice_request_busy = False
                        if self._voice_enabled:
                            self._voice_state = "listening"
        except Exception as error:
            logging.getLogger(__name__).exception(
                "Web UI voice command processing failed"
            )
            self._add_activity("VOICE COMMAND", str(error), "error")
        finally:
            with self._lock:
                self._speech_active = False
                if not self._pending_voice_command:
                    self._voice_request_busy = False
                    if self._voice_enabled and not stop_event.is_set():
                        self._voice_state = "listening"

    def get_runtime_status(self) -> dict[str, Any]:
        """Return real session, activity, route, and voice state for the dashboard."""
        with self._lock:
            return {
                "mode": self.mode,
                "last_route": self._last_route,
                "last_command": self._last_command,
                "activity_count": self._request_count,
                "uptime_seconds": int(time.monotonic() - self._started_at),
                "voice_enabled": self._voice_enabled,
                "voice_state": self._voice_state,
                "voice_error": self._voice_error,
                "shutdown_requested": self._shutdown_requested,
                "recent_activity": list(self._activity),
                "messages": list(self._messages),
            }


class Api:
    """The object pywebview exposes to JavaScript as window.pywebview.api."""

    def __init__(self):
        self._backend = _CommandBackend()

    def send_message(self, message):
        return self._backend.run(message)

    def set_mode(self, mode):
        return self._backend.set_mode(mode)

    def start_voice(self):
        return self._backend.start_voice()

    def stop_voice(self):
        return self._backend.stop_voice()

    def get_runtime_status(self):
        return self._backend.get_runtime_status()

    def get_system_health(self):
        from computer.system_stats import SystemStatsError, get_system_stats

        try:
            return get_system_stats()
        except SystemStatsError as error:
            return {"error": str(error)}

    def close_window(self):
        """Stop voice and close the native pywebview window."""
        self._backend.stop_voice()
        try:
            webview = _get_webview()
            for window in webview.windows:
                window.destroy()
            return {"closed": True}
        except Exception as error:
            logging.getLogger(__name__).exception("Could not close ALFRED Web UI")
            return {"closed": False, "error": str(error)}


def _screen_dimensions() -> tuple[int, int]:
    """Return the primary display dimensions, with a safe cross-platform fallback."""
    try:
        import ctypes

        return (
            int(ctypes.windll.user32.GetSystemMetrics(0)),
            int(ctypes.windll.user32.GetSystemMetrics(1)),
        )
    except (AttributeError, OSError, TypeError, ValueError):
        return 1366, 768


class Api:
    """The object pywebview exposes to JavaScript as window.pywebview.api."""

    def __init__(self):
        self._backend = _CommandBackend()
        self.window = None
        self._window_mode = "orb"
        self._window_scale = 1.0

    def send_message(self, message):
        return self._backend.run(message)

    def set_mode(self, mode):
        return self._backend.set_mode(mode)

    def start_voice(self):
        return self._backend.start_voice()

    def stop_voice(self):
        return self._backend.stop_voice()

    def get_runtime_status(self):
        return self._backend.get_runtime_status()

    def get_system_health(self):
        from computer.system_stats import SystemStatsError, get_system_stats

        try:
            return get_system_stats()
        except SystemStatsError as error:
            return {"error": str(error)}

    def _apply_window_geometry(self, mode: str):
        """Resize and position the same native window for orb or workspace use."""
        if self.window is None:
            return {"kind": "error", "text": "The ALFRED window is not ready yet."}

        screen_width, screen_height = _screen_dimensions()
        if mode == "orb":
            width, height = 220, 250
            x = max(8, screen_width - width - 34)
            y = max(35, min(90, screen_height - height - 20))
            always_on_top = True
        else:
            available_width = max(640, screen_width - 48)
            available_height = max(520, screen_height - 96)
            base_width = min(1440, available_width)
            base_height = min(900, available_height)
            width = min(
                available_width,
                max(640, round(base_width * self._window_scale)),
            )
            height = min(
                available_height,
                max(520, round(base_height * self._window_scale)),
            )
            x = max(0, (screen_width - width) // 2)
            y = max(0, (screen_height - height) // 2)
            always_on_top = False

        try:
            self.window.resize(width, height)
            self.window.move(x, y)
            self.window.on_top = always_on_top
        except Exception as error:
            logging.getLogger(__name__).exception(
                "Could not change ALFRED window geometry"
            )
            return {"kind": "error", "text": f"Window resize failed: {error}"}

        self._window_mode = mode
        return {
            "kind": "window",
            "mode": mode,
            "width": width,
            "height": height,
            "scale": self._window_scale,
        }

    def set_window_mode(self, mode):
        """Switch the existing window between compact orb and full workspace."""
        selected = str(mode or "").casefold().strip()
        if selected not in {"orb", "workspace"}:
            return {
                "kind": "error",
                "text": "Choose either orb or workspace view.",
            }
        if selected == "workspace":
            self._window_scale = 1.0
        return self._apply_window_geometry(selected)

    def set_window_scale(self, scale):
        """Resize the workspace while keeping it centred and inside the display."""
        try:
            selected = float(scale)
        except (TypeError, ValueError):
            return {"kind": "error", "text": "Window scale must be a number."}
        if not 0.75 <= selected <= 1.10:
            return {
                "kind": "error",
                "text": "Window scale must be between 75% and 110%.",
            }
        if self._window_mode != "workspace":
            return {
                "kind": "error",
                "text": "Open the workspace before changing its size.",
            }
        self._window_scale = selected
        return self._apply_window_geometry("workspace")

    def close_window(self):
        """Stop voice and close the native pywebview window."""
        self._backend.stop_voice()
        try:
            if self.window is not None:
                self.window.destroy()
            else:
                webview = _get_webview()
                for window in webview.windows:
                    window.destroy()
            return {"closed": True}
        except Exception as error:
            logging.getLogger(__name__).exception("Could not close ALFRED Web UI")
            return {"closed": False, "error": str(error)}


def launch():
    """Start ALFRED as a compact floating orb; expand to the dashboard on demand."""
    webview = _get_webview()
    api = Api()
    screen_width, screen_height = _screen_dimensions()
    width, height = 220, 250
    window = webview.create_window(
        "ALFRED",
        _INDEX_HTML,
        js_api=api,
        width=width,
        height=height,
        x=max(8, screen_width - width - 34),
        y=max(35, min(90, screen_height - height - 20)),
        min_size=(180, 180),
        resizable=True,
        frameless=True,
        easy_drag=False,
        shadow=True,
        on_top=True,
        background_color="#020914",
    )
    api.window = window
    webview.start()
