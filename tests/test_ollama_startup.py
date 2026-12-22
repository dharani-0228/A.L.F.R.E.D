import threading
import urllib.error

from ai_engine import ollama_startup


def test_existing_server_is_reused_without_starting_another(monkeypatch):
    monkeypatch.setattr(ollama_startup, "is_running", lambda: True)
    monkeypatch.setattr(
        ollama_startup.subprocess,
        "Popen",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(
            AssertionError("must reuse server")
        ),
    )
    assert ollama_startup.ensure_ollama() is True


def test_unreachable_server_is_reported_as_not_running(monkeypatch):
    def unavailable(*_args, **_kwargs):
        raise urllib.error.URLError("offline")

    monkeypatch.setattr(ollama_startup.urllib.request, "urlopen", unavailable)
    assert ollama_startup.is_running() is False


def test_background_warmup_reuses_an_already_running_thread(monkeypatch):
    class ExistingThread:
        def is_alive(self):
            return True

    active = ExistingThread()
    monkeypatch.setattr(ollama_startup, "_warmup_thread", active)
    monkeypatch.setattr(ollama_startup, "_warmup_lock", threading.Lock())
    monkeypatch.setattr(
        ollama_startup.threading,
        "Thread",
        lambda **_kwargs: (_ for _ in ()).throw(
            AssertionError("must not start twice")
        ),
    )
    assert ollama_startup.start_background_warmup() is active
