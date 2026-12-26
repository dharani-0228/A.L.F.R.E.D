import sys

import pytest

from computer import system_stats


class FakeVirtualMemory:
    percent = 58.37


class FakeDiskUsage:
    percent = 66.5


class FakePsutil:
    def __init__(self, cpu_percent=24.2):
        self._cpu_percent = cpu_percent
        self.disk_usage_calls = []

    def cpu_percent(self, interval=None):
        assert interval is None  # must be non-blocking for a GUI poll loop
        return self._cpu_percent

    def virtual_memory(self):
        return FakeVirtualMemory()

    def disk_usage(self, path):
        self.disk_usage_calls.append(path)
        return FakeDiskUsage()


class BrokenPsutil(FakePsutil):
    def disk_usage(self, path):
        raise OSError("drive not ready")


def test_get_system_stats_reads_and_rounds_real_values(monkeypatch):
    monkeypatch.setitem(sys.modules, "psutil", FakePsutil())

    stats = system_stats.get_system_stats()

    assert stats == {
        "cpu_percent": 24.2,
        "memory_percent": 58.4,
        "disk_percent": 66.5,
    }


def test_get_system_stats_reads_the_system_drive_root(monkeypatch):
    fake = FakePsutil()
    monkeypatch.setitem(sys.modules, "psutil", fake)

    system_stats.get_system_stats()

    assert fake.disk_usage_calls == [__import__("os").path.abspath(__import__("os").sep)]


def test_get_system_stats_requires_psutil(monkeypatch):
    monkeypatch.setitem(sys.modules, "psutil", None)

    with pytest.raises(system_stats.SystemStatsError) as excinfo:
        system_stats.get_system_stats()

    assert "pip install" in str(excinfo.value)


def test_get_system_stats_wraps_backend_errors(monkeypatch):
    monkeypatch.setitem(sys.modules, "psutil", BrokenPsutil())

    with pytest.raises(system_stats.SystemStatsError, match="drive not ready"):
        system_stats.get_system_stats()
