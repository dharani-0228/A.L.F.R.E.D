import queue
import threading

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
    assert app.messages.get_nowait() == (
        "voice_status",
        "Voice mode deactivated.",
    )
