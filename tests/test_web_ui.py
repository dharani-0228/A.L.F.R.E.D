from types import SimpleNamespace
import sys

import pytest

from core.command_processor import CommandResult
from interface import web_ui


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


def test_launch_requires_pywebview(monkeypatch):
    monkeypatch.setitem(sys.modules, "webview", None)

    with pytest.raises(web_ui.WebUIError) as excinfo:
        web_ui.launch()

    assert "pip install" in str(excinfo.value)


def test_launch_creates_window_and_starts(monkeypatch):
    calls = {}

    class FakeWebview:
        def create_window(self, title, url, **kwargs):
            calls["create_window"] = (title, url, kwargs)

        def start(self):
            calls["started"] = True

    monkeypatch.setitem(sys.modules, "webview", FakeWebview())

    web_ui.launch()

    assert calls["create_window"][0] == "ALFRED"
    assert calls["create_window"][1].endswith("alfred.html")
    assert isinstance(calls["create_window"][2]["js_api"], web_ui.Api)
    assert calls["started"] is True
