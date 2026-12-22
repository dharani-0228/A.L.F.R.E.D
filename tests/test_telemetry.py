from interface.diagnostics import (
    OK, WARN, check_cloud_engine, check_local_engine, check_memory,
    check_vision, run_diagnostics,
)
from interface.telemetry import (
    SystemTelemetry, format_uptime, parse_meminfo, parse_proc_stat,
)


def test_parse_proc_stat_returns_idle_and_total():
    text = "cpu  100 0 50 800 50 0 0 0 0 0\ncpu0 1 2 3 4"
    assert parse_proc_stat(text) == (850, 1000)
    assert parse_proc_stat("nothing useful") is None


def test_parse_meminfo_reports_used_percent():
    text = "MemTotal:       1000 kB\nMemFree: 10 kB\nMemAvailable:    250 kB\n"
    assert parse_meminfo(text) == 75.0
    assert parse_meminfo("MemTotal: 1000 kB") is None


def test_format_uptime():
    assert format_uptime(0) == "00:00:00"
    assert format_uptime(3725) == "01:02:05"
    assert format_uptime(100000) == "1d 03:46"
    assert format_uptime(-5) == "00:00:00"


def test_cpu_percent_uses_counter_deltas(monkeypatch):
    telemetry = SystemTelemetry()
    samples = iter([(100, 200), (150, 300)])
    monkeypatch.setattr(telemetry, "_cpu_counters", lambda: next(samples))
    assert telemetry.cpu_percent() is None      # needs two samples
    assert telemetry.cpu_percent() == 50.0      # 50 idle of 100 total


def test_telemetry_readings_are_bounded_or_none():
    telemetry = SystemTelemetry()
    for value in (telemetry.cpu_percent(), telemetry.ram_percent(), telemetry.disk_percent()):
        assert value is None or 0 <= value <= 100
    assert telemetry.uptime() >= 0


def test_local_engine_check(monkeypatch):
    class Response:
        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

    monkeypatch.setattr("urllib.request.urlopen", lambda *_a, **_k: Response())
    assert check_local_engine()[1:3] == ("ONLINE", OK)

    def refuse(*_a, **_k):
        raise OSError("refused")

    monkeypatch.setattr("urllib.request.urlopen", refuse)
    assert check_local_engine()[1:3] == ("OFFLINE", WARN)


def test_local_engine_check_waits_for_a_server_that_is_still_starting(monkeypatch):
    attempts = []

    class Response:
        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

    def flaky(*_a, **_k):
        attempts.append(1)
        if len(attempts) < 3:
            raise OSError("not ready")
        return Response()

    monkeypatch.setattr("urllib.request.urlopen", flaky)
    assert check_local_engine(retries=3, delay=0)[1:3] == ("ONLINE", OK)
    assert len(attempts) == 3


def test_cloud_engine_check_only_reads_the_key_status(monkeypatch):
    monkeypatch.setattr("ai_engine.cloud_config.GROQ_API_KEY", "secret-value")
    result = check_cloud_engine()
    assert result[1:3] == ("KEY LOADED", OK)
    assert "secret-value" not in " ".join(str(part) for part in result)
    monkeypatch.setattr("ai_engine.cloud_config.GROQ_API_KEY", None)
    assert check_cloud_engine()[1:3] == ("NO KEY", WARN)


def test_memory_check_counts_records(monkeypatch):
    monkeypatch.setattr("memory.long_term_memory.get_memories", lambda: [1, 2, 3])
    label, status, level, count = check_memory()
    assert (status, level, count) == ("3 RECORDS", OK, 3)
    monkeypatch.setattr("memory.long_term_memory.get_memories", lambda: [1])
    assert check_memory()[1] == "1 RECORD"

    def broken():
        raise RuntimeError("db locked")

    monkeypatch.setattr("memory.long_term_memory.get_memories", broken)
    assert check_memory()[1:3] == ("UNAVAILABLE", WARN)


def test_vision_check_reports_missing_pieces(monkeypatch):
    monkeypatch.setattr("importlib.util.find_spec", lambda _name: None)
    assert check_vision()[1] == "NOT INSTALLED"
    monkeypatch.setattr("importlib.util.find_spec", lambda _name: object())
    monkeypatch.setattr("shutil.which", lambda _name: None)
    monkeypatch.setattr("os.path.exists", lambda _path: False)
    monkeypatch.delenv("TESSERACT_CMD", raising=False)
    assert check_vision()[1] == "OCR MISSING"
    monkeypatch.setattr("shutil.which", lambda _name: "/usr/bin/tesseract")
    assert check_vision()[1:3] == ("READY", OK)


def test_run_diagnostics_never_raises(monkeypatch):
    def boom():
        raise RuntimeError("unexpected")

    monkeypatch.setattr("interface.diagnostics.check_memory", boom)
    results = run_diagnostics()
    assert len(results) == 4
    assert results[0][2] == WARN
