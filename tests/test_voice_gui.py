import queue
import threading
from types import SimpleNamespace

from interface.desktop_ui import AlfredDesktopApp


def test_voice_off_requests_a_non_blocking_worker_stop():
    app = object.__new__(AlfredDesktopApp)
    app.messages = queue.Queue()
    app._voice_enabled = True
    app._voice_stop = threading.Event()
    app._voice_pause = threading.Event()
    app._voice_pause.set()

    result = app._handle_command("voice off")

    assert result == "Voice mode deactivated."
    assert app._voice_stop.is_set()
    assert not app._voice_pause.is_set()
    assert app._voice_enabled is False
    assert app.messages.get_nowait() == ("voice_state", "off")


class FakeCanvas:
    def __init__(self):
        self.deleted = []
        self.created = []

    def delete(self, tag):
        self.deleted.append(tag)

    def create_oval(self, *args, **kwargs):
        self.created.append(("oval", args, kwargs))

    def create_arc(self, *args, **kwargs):
        self.created.append(("arc", args, kwargs))

    def create_line(self, *args, **kwargs):
        self.created.append(("line", args, kwargs))


def test_microphone_badge_is_drawn_only_while_voice_mode_is_enabled():
    app = object.__new__(AlfredDesktopApp)
    app._orb_canvas = FakeCanvas()
    app._voice_enabled = True
    app._voice_state = "listening"

    app._refresh_voice_indicator()

    assert "voice_indicator" in app._orb_canvas.deleted
    assert {kind for kind, _args, _kwargs in app._orb_canvas.created} == {
        "oval", "arc", "line"
    }
    assert all(
        item[2].get("tags") == "voice_indicator"
        for item in app._orb_canvas.created
    )

    app._voice_enabled = False
    app._refresh_voice_indicator()
    assert app._orb_canvas.created  # Previous drawing is removed by the tag.
    assert app._orb_canvas.deleted[-1] == "voice_indicator"


def test_voice_originated_reply_is_spoken_but_typed_reply_is_not(monkeypatch):
    app = object.__new__(AlfredDesktopApp)
    app.messages = queue.Queue()
    app._handle_command = lambda *_args: None
    app._refresh_memory_count = lambda: None
    spoken = []

    def fake_response(*_args, **kwargs):
        kwargs["on_route"]("local")
        return SimpleNamespace(text="Hello, I heard you.", route="local")

    monkeypatch.setattr(
        "interface.desktop_ui.respond_to_message",
        fake_response,
    )
    monkeypatch.setattr(
        "interface.voice_assistant.speak",
        lambda message: spoken.append(message),
    )

    app._process_message("Hello ALFRED", "local", speak_response=True)
    app._process_message("A typed question", "local", speak_response=False)

    assert spoken == ["Hello, I heard you."]
    assert app.messages.get_nowait() == ("route", "local")
    assert app.messages.get_nowait() == ("voice_state", "speaking")
    assert app.messages.get_nowait() == ("response", "Hello, I heard you.")
    assert app.messages.get_nowait() == ("route", "local")
    assert app.messages.get_nowait() == ("response", "Hello, I heard you.")


def test_typed_voice_on_command_gets_audible_confirmation(monkeypatch):
    app = object.__new__(AlfredDesktopApp)
    app.messages = queue.Queue()
    app._handle_command = lambda *_args: "Voice mode activated."
    app._refresh_memory_count = lambda: None
    app._voice_enabled = True
    app._voice_pause = threading.Event()
    app._voice_pause.set()
    spoken = []

    monkeypatch.setattr(
        "interface.voice_assistant.speak",
        lambda message: spoken.append(message),
    )

    app._process_message("voice on", "auto", speak_response=False)

    assert spoken == ["Voice mode activated."]



def test_explicit_voice_test_command_speaks_from_the_gui_process(monkeypatch):
    app = object.__new__(AlfredDesktopApp)
    app.messages = queue.Queue()
    app._handle_command = lambda *_args: None
    app._refresh_memory_count = lambda: None
    spoken = []

    monkeypatch.setattr(
        "interface.voice_assistant.speak",
        lambda message: spoken.append(message),
    )

    app._process_message("voice test", "local", speak_response=False)

    assert spoken == ["Sir, ALFRED's local speech output test is working."]
    assert app.messages.get_nowait() == ("route", "voice test")
    assert app.messages.get_nowait() == ("voice_state", "speaking")
    assert app.messages.get_nowait() == (
        "response", "Sir, ALFRED's local speech output test is working."
    )

def test_startup_explains_when_local_voice_profile_is_missing(monkeypatch):
    app = object.__new__(AlfredDesktopApp)
    app.messages = queue.Queue()
    app._voice_enabled = False

    monkeypatch.setattr(
        "interface.voice_assistant.voice_profile_is_ready",
        lambda: False,
    )

    result = app._start_voice_mode(announce=False)

    assert "python voice_test.py --enroll-voice" in result
    assert app.messages.get_nowait() == ("voice_setup_required", result)




def test_voice_start_waits_for_the_previous_listener_to_exit():
    release = threading.Event()
    worker = threading.Thread(target=release.wait, daemon=True)
    worker.start()
    try:
        app = object.__new__(AlfredDesktopApp)
        app._voice_thread = worker
        app._voice_enabled = False

        result = app._start_voice_mode(announce=False)

        assert "still stopping" in result
        assert worker.is_alive()
    finally:
        release.set()
        worker.join(timeout=1)
