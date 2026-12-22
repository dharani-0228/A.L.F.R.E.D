"""Lightweight system telemetry for ALFRED's HUD, using only the standard library.

Windows readings use the Win32 API through ctypes; Linux readings come from
/proc. Any reading that is unavailable on the current platform is returned as
None so the interface can show "--" instead of failing.
"""

from __future__ import annotations

import os
import shutil
import sys
import time


def parse_proc_stat(text: str):
    """Return (idle, total) jiffies from the first line of /proc/stat."""
    for line in text.splitlines():
        if line.startswith("cpu "):
            values = [int(item) for item in line.split()[1:]]
            if len(values) < 4:
                return None
            idle = values[3] + (values[4] if len(values) > 4 else 0)
            return idle, sum(values[:8])
    return None


def parse_meminfo(text: str):
    """Return used-memory percent from /proc/meminfo text."""
    fields = {}
    for line in text.splitlines():
        name, _, rest = line.partition(":")
        parts = rest.split()
        if parts and parts[0].isdigit():
            fields[name] = int(parts[0])
    total = fields.get("MemTotal")
    available = fields.get("MemAvailable")
    if not total or available is None:
        return None
    return max(0.0, min(100.0, 100.0 * (total - available) / total))


def format_uptime(seconds: float) -> str:
    """Format a duration as HH:MM:SS, or 'Nd HH:MM' once it passes a day."""
    seconds = max(0, int(seconds))
    days, remainder = divmod(seconds, 86400)
    hours, remainder = divmod(remainder, 3600)
    minutes, secs = divmod(remainder, 60)
    if days:
        return f"{days}d {hours:02d}:{minutes:02d}"
    return f"{hours:02d}:{minutes:02d}:{secs:02d}"


class SystemTelemetry:
    """Sample CPU, memory and disk load without third-party packages."""

    def __init__(self):
        self.started = time.monotonic()
        self._previous_cpu = None
        self._windows = sys.platform.startswith("win")

    def uptime(self) -> float:
        return time.monotonic() - self.started

    # -- CPU ---------------------------------------------------------------
    def _cpu_counters(self):
        """Return cumulative (idle, total) counters, or None if unsupported."""
        try:
            if self._windows:
                import ctypes
                from ctypes import wintypes

                idle, kernel, user = (wintypes.FILETIME() for _ in range(3))
                ok = ctypes.windll.kernel32.GetSystemTimes(
                    ctypes.byref(idle), ctypes.byref(kernel), ctypes.byref(user)
                )
                if not ok:
                    return None

                def value(ft):
                    return (ft.dwHighDateTime << 32) | ft.dwLowDateTime

                # Kernel time already includes idle time.
                return value(idle), value(kernel) + value(user)
            with open("/proc/stat", encoding="utf-8") as handle:
                return parse_proc_stat(handle.read())
        except (OSError, ValueError, AttributeError):
            return None

    def cpu_percent(self):
        """CPU load since the previous call, or None until two samples exist."""
        current = self._cpu_counters()
        previous, self._previous_cpu = self._previous_cpu, current
        if current is None or previous is None:
            return None
        idle = current[0] - previous[0]
        total = current[1] - previous[1]
        if total <= 0:
            return None
        return max(0.0, min(100.0, 100.0 * (total - idle) / total))

    # -- Memory ------------------------------------------------------------
    def ram_percent(self):
        try:
            if self._windows:
                import ctypes

                class MemoryStatus(ctypes.Structure):
                    _fields_ = [
                        ("dwLength", ctypes.c_ulong),
                        ("dwMemoryLoad", ctypes.c_ulong),
                        ("ullTotalPhys", ctypes.c_ulonglong),
                        ("ullAvailPhys", ctypes.c_ulonglong),
                        ("ullTotalPageFile", ctypes.c_ulonglong),
                        ("ullAvailPageFile", ctypes.c_ulonglong),
                        ("ullTotalVirtual", ctypes.c_ulonglong),
                        ("ullAvailVirtual", ctypes.c_ulonglong),
                        ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
                    ]

                status = MemoryStatus()
                status.dwLength = ctypes.sizeof(MemoryStatus)
                if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
                    return None
                return float(status.dwMemoryLoad)
            with open("/proc/meminfo", encoding="utf-8") as handle:
                return parse_meminfo(handle.read())
        except (OSError, ValueError, AttributeError):
            return None

    # -- Disk --------------------------------------------------------------
    def disk_percent(self):
        try:
            drive = os.path.splitdrive(os.getcwd())[0]
            usage = shutil.disk_usage(drive + os.sep if drive else os.sep)
            return 100.0 * usage.used / usage.total if usage.total else None
        except OSError:
            return None
