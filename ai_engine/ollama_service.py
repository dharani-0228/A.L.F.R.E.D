"""Compatibility adapter for starting Ollama after a refused AI request.

All process management lives in ollama_startup so application startup and
request-time recovery cannot launch competing Ollama servers.
"""
import errno
import urllib.error

from ai_engine.ollama_startup import ensure_ollama


_REFUSED_ERRNOS = {
    errno.ECONNREFUSED,
    61,       # macOS
    111,      # Linux
    10061,    # Windows Winsock
}


def start_ollama_after_connection_error(error):
    """Start Ollama only for a refused local connection; ignore other errors."""
    if not isinstance(error, urllib.error.URLError):
        return False
    reason = error.reason
    if not isinstance(reason, OSError):
        return False
    if getattr(reason, "errno", None) not in _REFUSED_ERRNOS:
        return False
    return ensure_ollama(timeout=20)
