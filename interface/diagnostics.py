"""Real startup checks shown by ALFRED's boot sequence.

Each check is quick, local and read-only. Nothing here contacts a cloud
service: the cloud check only confirms that a Groq key has been configured.
"""

from __future__ import annotations

import importlib.util
import os
import shutil
import time
import urllib.request

OK = "ok"
WARN = "warn"

OLLAMA_VERSION_URL = "http://127.0.0.1:11434/api/version"
_WINDOWS_TESSERACT = r"C:\Program Files\Tesseract-OCR\tesseract.exe"


def check_memory():
    try:
        from memory.long_term_memory import get_memories

        count = len(get_memories())
        return ("MEMORY LINK", f"{count} RECORD{'S' if count != 1 else ''}", OK, count)
    except Exception:
        return ("MEMORY LINK", "UNAVAILABLE", WARN, None)


def check_local_engine(timeout=0.6, retries=1, delay=0.8):
    """Ping the local Ollama server, retrying while it may still be starting."""
    for attempt in range(max(1, retries)):
        try:
            with urllib.request.urlopen(OLLAMA_VERSION_URL, timeout=timeout):
                return ("LOCAL ENGINE", "ONLINE", OK, None)
        except Exception:
            if attempt + 1 < retries:
                time.sleep(delay)
    return ("LOCAL ENGINE", "OFFLINE", WARN, None)


def check_cloud_engine():
    try:
        from ai_engine.cloud_config import GROQ_API_KEY

        if GROQ_API_KEY:
            return ("CLOUD ENGINE", "KEY LOADED", OK, None)
    except Exception:
        pass
    return ("CLOUD ENGINE", "NO KEY", WARN, None)


def check_vision():
    if importlib.util.find_spec("pytesseract") is None:
        return ("SCREEN VISION", "NOT INSTALLED", WARN, None)
    configured = os.getenv("TESSERACT_CMD")
    if shutil.which("tesseract") or (configured and os.path.exists(configured)) \
            or os.path.exists(_WINDOWS_TESSERACT):
        return ("SCREEN VISION", "READY", OK, None)
    return ("SCREEN VISION", "OCR MISSING", WARN, None)


def run_diagnostics(local_retries=1):
    """Return [(label, status text, level, extra)] for every subsystem."""
    checks = (
        check_memory,
        lambda: check_local_engine(retries=local_retries),
        check_cloud_engine,
        check_vision,
    )
    results = []
    for check in checks:
        try:
            results.append(check())
        except Exception:
            results.append(("SUBSYSTEM", "ERROR", WARN, None))
    return results
