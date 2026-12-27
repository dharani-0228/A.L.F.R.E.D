import sys

import pytest

from interface import web_ui


def test_api_send_message_returns_plain_response(monkeypatch):
    monkeypatch.setattr(
        web_ui.AlfredDesktopApp, "_handle_command", lambda self, message, mode: "hello back"
    )

    api = web_ui.Api()
    result = api.send_message("hi")

    assert result == {"kind": "response", "text": "hello back"}


def test_api_send_message_handles_mode_change(monkeypatch):
    def fake_handle_command(self, message, mode):
        self.messages.put(("mode", "cloud"))
        return "CLOUD mode selected."

    monkeypatch.setattr(web_ui.AlfredDesktopApp, "_handle_command", fake_handle_command)

    api = web_ui.Api()
    result = api.send_message("mode cloud")

    assert result["kind"] == "mode"
    assert result["mode"] == "cloud"
    assert api._backend.mode == "cloud"


def test_api_send_message_falls_back_to_ask_ai(monkeypatch):
    monkeypatch.setattr(
        web_ui.AlfredDesktopApp, "_handle_command", lambda self, message, mode: None
    )
    fake_ai_router = type(sys)("ai_engine.ai_router")
    fake_ai_router.ask_ai = lambda message, model: f"ai said: {message} ({model})"
    monkeypatch.setitem(sys.modules, "ai_engine.ai_router", fake_ai_router)

    api = web_ui.Api()
    result = api.send_message("what's the weather")

    assert result == {"kind": "response", "text": "ai said: what's the weather (auto)"}


def test_api_send_message_wraps_errors(monkeypatch):
    def raise_error(self, message, mode):
        raise RuntimeError("boom")

    monkeypatch.setattr(web_ui.AlfredDesktopApp, "_handle_command", raise_error)

    api = web_ui.Api()
    result = api.send_message("crash please")

    assert result["kind"] == "error"
    assert "boom" in result["text"]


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


def test_launch_wraps_backend_startup_failures(monkeypatch):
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
    calls = {}

    class FakeWindow:
        pass

    class FakeWebview:
        def create_window(self, title, url, **kwargs):
            calls["create_window"] = (title, url, kwargs)
            return FakeWindow()

        def start(self):
            calls["started"] = True

    monkeypatch.setitem(sys.modules, "webview", FakeWebview())

    web_ui.launch()

    assert calls["create_window"][0] == "ALFRED"
    assert calls["create_window"][1].endswith("alfred.html")
    assert calls["create_window"][2]["width"] == web_ui._ORB_SIZE[0]
    assert calls["create_window"][2]["height"] == web_ui._ORB_SIZE[1]
    assert calls["create_window"][2]["frameless"] is True
    assert calls["create_window"][2]["transparent"] is True
    assert isinstance(calls["create_window"][2]["js_api"], web_ui.Api)
    assert calls["started"] is True


def test_api_expand_and_collapse_window():
    calls = []

    class FakeWindow:
        x = 100
        y = 120
        on_top = True

        def resize(self, width, height):
            calls.append(("resize", width, height))

        def move(self, x, y):
            calls.append(("move", x, y))

        def destroy(self):
            calls.append(("destroy",))

    api = web_ui.Api()
    win = FakeWindow()
    api.set_window(win)

    assert api.apply_orb_shape() == {"ok": True}
    assert api.move_orb(15, -10) == {"ok": True}
    assert ("move", 115, 110) in calls

    assert api.expand_to_workspace() == {"ok": True}
    assert ("resize", *web_ui._WORKSPACE_SIZE) in calls
    assert win.on_top is False

    assert api.collapse_to_orb() == {"ok": True}
    assert ("resize", *web_ui._ORB_SIZE) in calls
    assert ("move", 100, 120) in calls
    assert win.on_top is True

    assert api.close_app() == {"ok": True}
    assert ("destroy",) in calls
