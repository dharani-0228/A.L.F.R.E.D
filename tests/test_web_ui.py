from pathlib import Path
from types import SimpleNamespace
import sys

import pytest

from core.command_processor import CommandResult
from interface import web_ui


def test_web_ui_reuses_native_arc_reactor_visual():
    html = Path(web_ui._INDEX_HTML).read_text(encoding="utf-8")
    script = Path(web_ui._ASSETS_DIR, "alfred.js").read_text(encoding="utf-8")

    assert 'id="orb-canvas"' in html
    assert "class OrbCoreRenderer" in script
    assert "ORB_STATE_PARAMS" in script
    assert "setVoiceState(enabled, state)" in script
    assert 'setWindowMode("workspace")' in script
    assert 'id="compact-controls"' not in html


def test_web_ui_keeps_conversation_history_hidden_until_requested():
    html = Path(web_ui._INDEX_HTML).read_text(encoding="utf-8")
    script = Path(web_ui._ASSETS_DIR, "alfred.js").read_text(encoding="utf-8")

    # The orb is the default hero. Conversation history stays available behind
    # a small toolbar toggle instead of occupying the area below the orb.
    assert 'class="panel chat-panel"' in html
    assert 'id="chat-log"' in html
    assert 'id="chat-toggle-btn"' in html
    assert ".chat-panel {" in html
    assert "display: none" in html
    assert "body.workspace-mode.show-chat .chat-panel { display: flex; }" in html
    assert "width: min(100%, 820px); flex: 1 1 auto" in html
    # Assert the final, effective orb sizes rather than a stale earlier rule.
    assert "body.workspace-mode #orb-wrap {\n    --orb-size: min(66vh, 590px);" in html
    assert "body.workspace-mode.show-chat #orb-wrap { --orb-size: min(32vh, 280px); }" in html
    assert "body.workspace-mode.show-chat #orb-wrap { --orb-size: min(28vh, 230px); }" in html
    assert "min(48vh, 420px)" not in html
    assert "@media (max-height: 780px)" in html
    assert "grid-template-columns:132px minmax(0,1fr);" in html
    assert 'Fit workspace to screen' not in html
    assert "toggleConversation()" in html
    assert "function toggleConversation()" in script
    assert 'getElementById("chat-log")' in script
    assert 'getElementById("hero-readout")' not in script


def test_web_ui_drops_system_log_and_recent_activity_panels():
    html = Path(web_ui._INDEX_HTML).read_text(encoding="utf-8")
    script = Path(web_ui._ASSETS_DIR, "alfred.js").read_text(encoding="utf-8")

    assert "SYSTEM LOG" not in html
    assert "RECENT ACTIVITY" not in html
    assert 'id="event-log"' not in html
    assert 'id="recent-activity"' not in html
    assert "function addLog(" not in script
    assert "function updateRecentActivity(" not in script
    # CORE SERVICES (left) and SYSTEM STATUS/TELEMETRY (right) remain.
    assert 'class="panel service-panel"' in html
    assert 'class="panel status-panel"' in html


def test_web_launcher_uses_native_startup_bootstrap():
    project_root = Path(__file__).resolve().parents[1]
    launcher = (project_root / "run_web_gui.py").read_text(encoding="utf-8")

    assert "import core.storage" in launcher
    assert "configure_logging()" in launcher
    assert "start_background_warmup()" in launcher
    assert "from interface.web_ui import launch" in launcher


def test_windows_launcher_ignores_webview_override_and_uses_native(monkeypatch):
    import run_web_gui

    calls = []
    monkeypatch.setattr(run_web_gui.sys, "platform", "win32")
    monkeypatch.setenv("ALFRED_USE_WEBVIEW", "1")
    monkeypatch.setattr(run_web_gui, "configure_logging", lambda: None)
    monkeypatch.setattr(run_web_gui, "start_background_warmup", lambda: None)
    monkeypatch.setattr(run_web_gui, "launch_native", lambda: calls.append("native"))
    monkeypatch.setattr(run_web_gui, "launch", lambda: calls.append("webview"))

    run_web_gui.main()

    assert calls == ["native"]


def test_voice_restart_waits_until_previous_listener_thread_exits():
    import threading

    backend = web_ui._CommandBackend()
    release = threading.Event()
    worker = threading.Thread(target=release.wait, daemon=True)
    worker.start()
    backend._voice_thread = worker
    backend.voice_enabled = False
    backend._voice_stop.set()

    try:
        result = backend.start_voice()

        assert result["kind"] == "error"
        assert "still stopping" in result["text"]
        assert backend._voice_thread is worker
        assert backend._voice_stop.is_set()
    finally:
        release.set()
        worker.join(timeout=1)


def test_api_send_message_uses_shared_assistant_service(monkeypatch):
    monkeypatch.setattr(web_ui, "handle_command", lambda message, mode: None)

    def fake_response(message, mode, *, on_route):
        on_route("cloud")
        return SimpleNamespace(text="hello back", route="cloud")

    monkeypatch.setattr(web_ui, "respond_to_message", fake_response)

    api = web_ui.Api()
    result = api.send_message("hi")

    assert result == {"kind": "response", "text": "hello back", "route": "cloud"}
    status = api.get_runtime_status()
    assert status["activity_count"] == 1
    assert status["last_route"] == "CLOUD"
    assert status["messages"][-1]["text"] == "hello back"


def test_api_send_message_returns_shared_command_result(monkeypatch):
    monkeypatch.setattr(
        web_ui,
        "handle_command",
        lambda message, mode: CommandResult("Application opened."),
    )

    api = web_ui.Api()
    result = api.send_message("open calculator")

    assert result == {
        "kind": "response",
        "text": "Application opened.",
        "route": "command",
    }
    assert api.get_runtime_status()["last_route"] == "COMMAND"


def test_api_marks_missing_command_targets_as_alerts(monkeypatch):
    monkeypatch.setattr(
        web_ui,
        "handle_command",
        lambda message, mode: CommandResult("Target not found."),
    )

    api = web_ui.Api()
    result = api.send_message("open missing application")

    assert result["kind"] == "error"
    assert "not found" in result["text"].casefold()
    assert api.get_runtime_status()["recent_activity"][-1]["level"] == "error"


def test_api_send_message_handles_mode_change():
    api = web_ui.Api()
    result = api.send_message("mode cloud")

    assert result["kind"] == "mode"
    assert result["mode"] == "cloud"
    assert api.get_runtime_status()["mode"] == "cloud"


def test_api_mode_switch_updates_backend():
    api = web_ui.Api()
    result = api.set_mode("local")

    assert result["kind"] == "mode"
    assert result["mode"] == "local"
    assert api.get_runtime_status()["mode"] == "local"


def test_api_mode_switch_rejects_unknown_mode():
    api = web_ui.Api()
    result = api.set_mode("remote")

    assert result["kind"] == "error"
    assert "Auto, Local, or Cloud" in result["text"]


def test_api_start_voice_exposes_bootstrap_method_result(monkeypatch):
    api = web_ui.Api()

    def fake_start_voice():
        api._backend.voice_enabled = True
        api._backend.voice_state = "preparing"
        api._backend.voice_revision += 1
        return {"kind": "voice", "text": "Listener starting."}

    monkeypatch.setattr(api._backend, "start_voice", fake_start_voice)

    result = api.start_voice()

    assert result["kind"] == "voice"
    assert result["voice_enabled"] is True
    assert result["voice_state"] == "preparing"
    assert result["voice_revision"] == 1


def test_api_voice_command_surfaces_activation_result(monkeypatch):
    monkeypatch.setattr(
        web_ui,
        "handle_command",
        lambda message, mode: CommandResult("Voice mode", action="voice_on"),
    )
    api = web_ui.Api()
    monkeypatch.setattr(
        api._backend,
        "start_voice",
        lambda: {"kind": "error", "text": "Enroll your voice first."},
    )

    result = api.send_message("voice on")

    assert result["kind"] == "error"
    assert "Enroll your voice" in result["text"]


def test_api_send_message_wraps_errors(monkeypatch):
    def raise_error(message, mode):
        raise RuntimeError("boom")

    monkeypatch.setattr(web_ui, "handle_command", raise_error)

    api = web_ui.Api()
    result = api.send_message("crash please")

    assert result["kind"] == "error"
    assert "boom" in result["text"]


def test_api_rejects_empty_input_without_counting_a_request():
    api = web_ui.Api()

    result = api.send_message("   ")

    assert result["kind"] == "error"
    assert api.get_runtime_status()["activity_count"] == 0


def test_runtime_status_contains_live_session_fields():
    api = web_ui.Api()
    api._backend._add_activity("TEST", "Runtime event", "success")
    status = api.get_runtime_status()

    assert status["mode"] == "auto"
    assert status["uptime_seconds"] >= 0
    assert status["recent_activity"][-1]["label"] == "TEST"
    assert status["voice_enabled"] is False
    assert status["voice_state"] == "off"


def test_api_get_system_health_returns_real_stats(monkeypatch):
    monkeypatch.setattr(
        "computer.system_stats.get_system_stats",
        lambda: {"cpu_percent": 10.0, "memory_percent": 20.0, "disk_percent": 30.0},
    )

    api = web_ui.Api()
    result = api.get_system_health()

    assert result == {"cpu_percent": 10.0, "memory_percent": 20.0, "disk_percent": 30.0}


def test_api_get_system_health_reports_unavailable(monkeypatch):
    from computer.system_stats import SystemStatsError

    def raise_unavailable():
        raise SystemStatsError("not installed")

    monkeypatch.setattr("computer.system_stats.get_system_stats", raise_unavailable)

    api = web_ui.Api()
    result = api.get_system_health()

    assert "not installed" in result["error"]


def test_api_switches_between_compact_orb_and_workspace(monkeypatch):
    class FakeWindow:
        def __init__(self):
            self.geometry = None
            self.on_top = None

        def resize(self, width, height):
            self.geometry = (width, height, self.geometry[2] if self.geometry else None)

        def move(self, x, y):
            self.geometry = (
                self.geometry[0] if self.geometry else None,
                self.geometry[1] if self.geometry else None,
                (x, y),
            )

    monkeypatch.setattr(web_ui, "_screen_dimensions", lambda: (1920, 1080))
    api = web_ui.Api()
    window = FakeWindow()
    monkeypatch.setattr(web_ui, "_APP_WINDOW", window)

    workspace = api.set_window_mode("workspace")
    assert workspace == {
        "kind": "window",
        "mode": "workspace",
        "width": 1440,
        "height": 900,
        "scale": 1.0,
        "fullscreen": False,
        "maximized": False,
    }
    assert window.geometry == (1440, 900, (240, 90))
    assert window.on_top is False

    orb = api.set_window_mode("orb")
    assert orb["mode"] == "orb"
    assert window.geometry == (190, 190, (1696, 90))
    assert window.on_top is True


def test_api_rejects_unknown_window_mode(monkeypatch):
    api = web_ui.Api()
    monkeypatch.setattr(web_ui, "_APP_WINDOW", object())

    result = api.set_window_mode("minimised")

    assert result == {
        "kind": "error",
        "text": "Window mode must be 'orb' or 'workspace'.",
    }


def test_api_minimizes_through_pywebview_public_api(monkeypatch):
    class FakeWindow:
        minimized = False

        def minimize(self):
            self.minimized = True

    window = FakeWindow()
    api = web_ui.Api()
    monkeypatch.setattr(web_ui, "_APP_WINDOW", window)

    result = api.minimize_window()

    assert result == {"kind": "window", "mode": "minimized"}
    assert window.minimized is True


def test_api_leaves_fullscreen_before_switching_to_orb(monkeypatch):
    class FakeWindow:
        def __init__(self):
            self.fullscreen = False
            self.toggle_calls = 0

        def toggle_fullscreen(self):
            self.fullscreen = not self.fullscreen
            self.toggle_calls += 1

        def resize(self, width, height):
            self.size = (width, height)

        def move(self, x, y):
            self.position = (x, y)

    monkeypatch.setattr(web_ui, "_screen_dimensions", lambda: (1920, 1080))
    api = web_ui.Api()
    window = FakeWindow()
    monkeypatch.setattr(web_ui, "_APP_WINDOW", window)

    api._window_mode = "workspace"
    api._is_fullscreen = True
    window.fullscreen = True

    result = api.set_window_mode("orb")

    assert result["mode"] == "orb"
    assert window.fullscreen is False
    assert window.toggle_calls == 1
    assert api._is_fullscreen is False
    assert window.size == (190, 190)


def test_api_toggles_maximize_and_restore(monkeypatch):
    class FakeWindow:
        def __init__(self):
            self.maximized = False
            self.calls = []

        def maximize(self):
            self.maximized = True
            self.calls.append("maximize")

        def restore(self):
            self.maximized = False
            self.calls.append("restore")

    api = web_ui.Api()
    api._window_mode = "workspace"
    window = FakeWindow()
    monkeypatch.setattr(web_ui, "_APP_WINDOW", window)

    maximized = api.toggle_maximize()
    assert maximized == {
        "kind": "window",
        "mode": "maximized",
        "fullscreen": False,
        "maximized": True,
    }
    assert window.maximized is True

    restored = api.toggle_maximize()
    assert restored["mode"] == "workspace"
    assert restored["maximized"] is False
    assert window.maximized is False
    assert window.calls == ["maximize", "restore"]


def test_api_restores_maximized_window_before_collapsing_to_orb(monkeypatch):
    class FakeWindow:
        def __init__(self):
            self.maximized = True

        def restore(self):
            self.maximized = False

        def resize(self, width, height):
            self.size = (width, height)

        def move(self, x, y):
            self.position = (x, y)

    monkeypatch.setattr(web_ui, "_screen_dimensions", lambda: (1920, 1080))
    api = web_ui.Api()
    api._window_mode = "workspace"
    api._is_maximized = True
    window = FakeWindow()
    monkeypatch.setattr(web_ui, "_APP_WINDOW", window)

    result = api.set_window_mode("orb")

    assert result["mode"] == "orb"
    assert result["maximized"] is False
    assert window.maximized is False
    assert window.size == (190, 190)


def test_api_fullscreen_exits_maximize_before_entering_fullscreen(monkeypatch):
    class FakeWindow:
        def __init__(self):
            self.maximized = True
            self.fullscreen = False

        def restore(self):
            self.maximized = False

        def toggle_fullscreen(self):
            self.fullscreen = not self.fullscreen

    api = web_ui.Api()
    api._window_mode = "workspace"
    api._is_maximized = True
    window = FakeWindow()
    monkeypatch.setattr(web_ui, "_APP_WINDOW", window)

    result = api.toggle_fullscreen()

    assert result["fullscreen"] is True
    assert result["maximized"] is False
    assert window.maximized is False
    assert window.fullscreen is True


def test_api_voice_toggle_uses_current_backend_state(monkeypatch):
    api = web_ui.Api()
    backend = api._backend
    calls = []

    def start_voice():
        calls.append("start")
        with backend._lock:
            backend.voice_enabled = True
            backend.voice_state = "preparing"
            backend.voice_error = None
            backend.voice_revision += 1
        return {"kind": "voice", "text": "Preparing voice."}

    def stop_voice():
        calls.append("stop")
        with backend._lock:
            backend.voice_enabled = False
            backend.voice_state = "off"
            backend.voice_revision += 1
        return {"kind": "voice", "text": "Voice stopped."}

    monkeypatch.setattr(backend, "start_voice", start_voice)
    monkeypatch.setattr(backend, "stop_voice", stop_voice)

    started = api.toggle_voice()
    stopped = api.toggle_voice()

    assert calls == ["start", "stop"]
    assert started["voice_enabled"] is True
    assert started["voice_state"] == "preparing"
    assert stopped["voice_enabled"] is False
    assert stopped["voice_state"] == "off"
    assert stopped["voice_revision"] > started["voice_revision"]


def test_runtime_status_contains_voice_and_window_revisions():
    api = web_ui.Api()

    status = api.get_runtime_status()

    assert status["voice_revision"] == 0
    assert status["window_mode"] == "workspace"
    assert status["window_fullscreen"] is False
    assert status["window_maximized"] is False


def test_webview_uses_native_titlebar_and_voice_button_uses_synchronized_api():
    html = Path(web_ui._INDEX_HTML).read_text(encoding="utf-8")
    script = Path(web_ui._ASSETS_DIR, "alfred.js").read_text(encoding="utf-8")

    assert 'id="maximize-btn"' not in html
    assert 'id="fullscreen-btn"' not in html
    assert 'id="minimize-btn"' not in html
    assert 'onclick="toggleMaximize()"' not in html
    assert 'onclick="toggleFullscreen()"' not in html
    assert 'onclick="minimizeWindow()"' not in html
    assert 'onclick="closeAlfred()"' not in html
    assert '<body class="workspace-mode">' in html
    assert 'aria-pressed="false"' in html
    assert 'aria-label="Turn voice listening on"' in html
    assert 'aria-label' in script
    assert '"Turn voice listening off"' in script
    assert "window.pywebview.api.toggle_voice()" in script
    assert "function applyVoiceState(status)" in script
    assert "status.voice_revision" in script
    assert "applyVoiceState(lastStatus.voice_state)" not in script
    assert "const enabled = Boolean(lastStatus && lastStatus.voice_enabled)" not in script


def test_api_resizes_workspace_within_display(monkeypatch):
    class FakeWindow:
        def resize(self, width, height):
            self.size = (width, height)

        def move(self, x, y):
            self.position = (x, y)

    monkeypatch.setattr(web_ui, "_screen_dimensions", lambda: (1366, 768))
    api = web_ui.Api()
    window = FakeWindow()
    monkeypatch.setattr(web_ui, "_APP_WINDOW", window)
    api.set_window_mode("workspace")

    result = api.set_window_scale(0.8)

    assert result["scale"] == 0.8
    assert window.size == (1054, 538)
    assert window.position == (156, 115)


def test_api_rejects_invalid_window_scale():
    api = web_ui.Api()

    result = api.set_window_scale(1.4)

    assert result["kind"] == "error"


def test_api_does_not_expose_native_window_object():
    api = web_ui.Api()

    assert not hasattr(api, "window")


def test_launch_requires_pywebview(monkeypatch):
    monkeypatch.setattr(web_ui.os, "name", "posix")
    monkeypatch.setitem(sys.modules, "webview", None)

    with pytest.raises(web_ui.WebUIError) as excinfo:
        web_ui.launch()

    assert "pip install" in str(excinfo.value)


def test_launch_wraps_backend_startup_failures(monkeypatch):
    monkeypatch.setattr(web_ui.os, "name", "posix")

    class FakeWebview:
        def create_window(self, title, url, **kwargs):
            raise OSError('Die DLL "WebView2Loader.dll" wurde nicht gefunden.')

        def start(self):
            raise AssertionError("should not be reached")

    monkeypatch.setitem(sys.modules, "webview", FakeWebview())

    with pytest.raises(web_ui.WebUIError) as excinfo:
        web_ui.launch()

    message = str(excinfo.value)
    assert "WebView2" in message
    assert "WebView2Loader.dll" in message
    assert "pywebview[gtk]" in message


def test_launch_creates_window_and_starts(monkeypatch):
    monkeypatch.setattr(web_ui.os, "name", "nt")
    calls = {}

    class FakeWindow:
        def resize(self, width, height):
            calls["resize"] = (width, height)

        def move(self, x, y):
            calls["move"] = (x, y)

        def destroy(self):
            calls["destroyed"] = True

    class FakeWebview:
        windows = []

        def create_window(self, title, url, **kwargs):
            calls["create_window"] = (title, url, kwargs)
            window = FakeWindow()
            self.windows.append(window)
            return window

        def start(self, **kwargs):
            calls["started"] = True
            calls["start_kwargs"] = kwargs

    monkeypatch.setitem(sys.modules, "webview", FakeWebview())
    monkeypatch.setattr(web_ui, "_APP_WINDOW", None)

    web_ui.launch()

    assert calls["create_window"][0] == "ALFRED"
    assert calls["create_window"][1].endswith("alfred.html")
    assert isinstance(calls["create_window"][2]["js_api"], web_ui.Api)
    assert calls["create_window"][2]["width"] == 1440
    assert calls["create_window"][2]["height"] == 900
    assert calls["create_window"][2]["frameless"] is False
    assert calls["create_window"][2]["min_size"] == (850, 580)
    assert calls["create_window"][2]["on_top"] is False
    assert calls["create_window"][2]["transparent"] is False
    assert isinstance(web_ui._APP_WINDOW, FakeWindow)
    assert not hasattr(calls["create_window"][2]["js_api"], "window")
    assert calls["started"] is True
    assert calls["start_kwargs"] == {}


def test_web_ui_starts_as_compact_orb_and_keeps_workspace_panels():
    html = Path(web_ui._INDEX_HTML).read_text(encoding="utf-8")
    script = Path(web_ui._ASSETS_DIR, "alfred.js").read_text(encoding="utf-8")

    assert '<body class="orb-only">' in html
    assert "body.workspace-mode #app" in html
    assert "grid-template-columns: minmax(178px, 225px) minmax(0, 1fr) minmax(190px, 245px)" in html
    assert "body.workspace-mode .right-column" in html
    assert "body.workspace-mode.show-chat .chat-panel { display: flex; }" in html
    assert 'event.key === "Escape"' in script
    assert 'setWindowMode("orb")' in script
    assert 'rgba(20, 120, 62, 0.10)' not in script


def test_web_ui_api_defaults_to_orb_mode():
    api = web_ui.Api()
    assert api._window_mode == "orb"


def test_web_ui_launches_as_small_topmost_orb(monkeypatch):
    calls = {}

    class FakeWebview:
        def create_window(self, title, url, **kwargs):
            calls.update(kwargs)
            return object()

        def start(self):
            calls["started"] = True

    monkeypatch.setattr(web_ui, "_get_webview", lambda: FakeWebview())
    monkeypatch.setattr(web_ui, "_screen_dimensions", lambda: (1920, 1080))

    web_ui.launch()

    assert calls["width"] == 190
    assert calls["height"] == 190
    assert calls["x"] == 1696
    assert calls["y"] == 810
    assert calls["min_size"] == (160, 160)
    assert calls["on_top"] is True
    assert calls["started"] is True
