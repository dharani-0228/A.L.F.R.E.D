"""Read-only system resource stats (CPU, memory, disk) for the desktop UI.

Everything here only reads current utilization; nothing changes a file, a
setting, or a running process. Uses psutil, an optional dependency declared
in requirements-desktop.txt, loaded lazily so importing this module never
fails just because psutil isn't installed yet.
"""

import os


class SystemStatsError(Exception):
    """Raised when system stats can't be read."""


def _get_psutil():
    """Load the optional psutil dependency only when needed."""
    try:
        import psutil
    except ImportError as error:
        raise SystemStatsError(
            "System health monitoring is not installed. Install it with: "
            "python -m pip install -r requirements-desktop.txt"
        ) from error
    return psutil


def get_system_stats():
    """Return current CPU, memory and disk usage as percentages (0-100).

    The result is a dict with cpu_percent, memory_percent and disk_percent,
    each a float rounded to one decimal place.
    """
    psutil = _get_psutil()
    try:
        cpu_percent = psutil.cpu_percent(interval=None)
        memory_percent = psutil.virtual_memory().percent
        disk_root = os.path.abspath(os.sep)
        disk_percent = psutil.disk_usage(disk_root).percent
    except SystemStatsError:
        raise
    except Exception as error:
        raise SystemStatsError(f"Could not read system stats: {error}") from error
    return {
        "cpu_percent": round(float(cpu_percent), 1),
        "memory_percent": round(float(memory_percent), 1),
        "disk_percent": round(float(disk_percent), 1),
    }
