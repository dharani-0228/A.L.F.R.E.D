import errno
import urllib.error

from ai_engine import ollama_service as service


def test_only_connection_refused_attempts_startup(monkeypatch):
    calls = []
    monkeypatch.setattr(
        service, "ensure_ollama",
        lambda **kwargs: calls.append(kwargs) or True,
    )

    error = urllib.error.URLError(
        ConnectionRefusedError(errno.ECONNREFUSED, "refused")
    )

    assert service.start_ollama_after_connection_error(error) is True
    assert calls == [{"timeout": 20}]


def test_ollama_recovery_reports_startup_failure(monkeypatch):
    monkeypatch.setattr(service, "ensure_ollama", lambda **_kwargs: False)
    error = urllib.error.URLError(
        ConnectionRefusedError(errno.ECONNREFUSED, "refused")
    )
    assert service.start_ollama_after_connection_error(error) is False


def test_other_errors_do_not_attempt_startup(monkeypatch):
    calls = []
    monkeypatch.setattr(
        service, "ensure_ollama",
        lambda **kwargs: calls.append(kwargs) or True,
    )

    http_error = urllib.error.HTTPError(
        "http://localhost:11434", 404, "not found", {}, None
    )
    other_error = urllib.error.URLError(OSError("network unreachable"))

    assert service.start_ollama_after_connection_error(http_error) is False
    assert service.start_ollama_after_connection_error(other_error) is False
    assert calls == []
