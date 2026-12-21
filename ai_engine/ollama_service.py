"""Start the local Ollama server on demand; never stop an existing server."""
import os
import shutil
import subprocess
import threading
import time
import urllib.error
import urllib.request

_lock = threading.Lock()
_process = None
_URL = "http://localhost:11434/api/tags"


def _ready():
    try:
        with urllib.request.urlopen(_URL, timeout=1) as response:
            return response.status == 200
    except (OSError, urllib.error.URLError):
        return False


def start_ollama_after_connection_error(error):
    """Only start on a refused local connection, not HTTP or model errors."""
    global _process
    if not isinstance(error, urllib.error.URLError):
        return False
    reason = error.reason
    if not isinstance(reason, OSError) or getattr(reason, "errno", None) not in (61, 111, 10061):
        return False
    with _lock:
        if _ready():
            return True
        if _process is None or _process.poll() is not None:
            executable = shutil.which("ollama")
            if not executable:
                return False
            try:
                _process = subprocess.Popen(
                    [executable, "serve"],
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0,
                )
            except OSError:
                return False
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline:
            if _ready():
                return True
            if _process.poll() is not None:
                return False
            time.sleep(0.25)
        return False
