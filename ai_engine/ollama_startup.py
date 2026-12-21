"""Start the local Ollama server if it is not already running."""
import logging
import os
import shutil
import subprocess
import time
import urllib.error
import urllib.request

URL = "http://127.0.0.1:11434/api/version"


def is_running():
    try:
        with urllib.request.urlopen(URL, timeout=1) as response:
            return response.status == 200
    except (OSError, urllib.error.URLError):
        return False


def ensure_ollama(timeout=15):
    """Reuse an existing server or start one, then wait briefly for readiness."""
    if is_running():
        return True
    executable = shutil.which("ollama")
    if not executable:
        logging.warning("Ollama executable not found on PATH.")
        return False
    try:
        subprocess.Popen(
            [executable, "serve"],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
        )
    except OSError as exc:
        logging.warning("Could not start Ollama: %s", exc)
        return False
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if is_running():
            return True
        time.sleep(0.3)
    logging.warning("Ollama did not become ready in time.")
    return False

def warm_model():
    """Preload the local model for a short period after startup."""
    import json
    if not ensure_ollama():
        return False
    request = urllib.request.Request(
        "http://127.0.0.1:11434/api/generate",
        data=json.dumps({
            "model": "nemotron-3-nano:4b",
            "prompt": "",
            "stream": False,
            "keep_alive": "30m",
        }).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=180) as response:
            return response.status == 200
    except (OSError, urllib.error.URLError) as exc:
        logging.warning("Ollama model warm-up failed: %s", exc)
        return False
