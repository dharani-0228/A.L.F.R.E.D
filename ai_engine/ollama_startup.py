"""Reliable, non-blocking Ollama startup shared by ALFRED's interfaces."""
from __future__ import annotations

import json
import logging
import os
import shutil
import subprocess
import threading
import time
import urllib.error
import urllib.request


URL = "http://127.0.0.1:11434/api/version"
GENERATE_URL = "http://127.0.0.1:11434/api/generate"

_server_lock = threading.Lock()
_server_process = None
_warmup_lock = threading.Lock()
_warmup_thread = None


def is_running() -> bool:
    """Return whether the local Ollama HTTP service is responding."""
    try:
        with urllib.request.urlopen(URL, timeout=1) as response:
            return response.status == 200
    except (OSError, urllib.error.URLError):
        return False


def ensure_ollama(timeout: float = 15) -> bool:
    """Reuse an existing Ollama server or start one exactly once per process."""
    global _server_process

    if is_running():
        return True

    with _server_lock:
        # Another ALFRED startup thread may have started it while we waited.
        if is_running():
            return True

        if _server_process is None or _server_process.poll() is not None:
            executable = shutil.which("ollama")
            if not executable:
                logging.warning("Ollama executable was not found on PATH.")
                return False
            try:
                creation_flags = (
                    getattr(subprocess, "CREATE_NO_WINDOW", 0)
                    if os.name == "nt" else 0
                )
                _server_process = subprocess.Popen(
                    [executable, "serve"],
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    creationflags=creation_flags,
                    # Keep Ollama in its normal Windows-managed storage location.
                    env=os.environ.copy(),
                )
            except OSError:
                logging.exception("Could not start the Ollama server.")
                _server_process = None
                return False

        deadline = time.monotonic() + max(0.1, timeout)
        while time.monotonic() < deadline:
            if is_running():
                return True
            if _server_process is not None and _server_process.poll() is not None:
                logging.error(
                    "Ollama server exited during startup (code %s).",
                    _server_process.returncode,
                )
                _server_process = None
                return False
            time.sleep(0.25)

    logging.warning("Ollama did not become ready within %.1f seconds.", timeout)
    return False


def warm_model() -> bool:
    """Ensure Ollama is ready and preload the configured local model."""
    if not ensure_ollama():
        return False

    request = urllib.request.Request(
        GENERATE_URL,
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
            payload = json.loads(response.read().decode("utf-8"))
        if payload.get("error"):
            logging.warning("Ollama model warm-up was rejected: %s", payload["error"])
            return False
        return True
    except (OSError, urllib.error.URLError, ValueError) as error:
        logging.warning("Ollama model warm-up failed: %s", error)
        return False


def _warmup_worker() -> None:
    try:
        warm_model()
    except Exception:
        # Startup is best-effort; the UI should still open and report the issue.
        logging.exception("Unexpected error during Ollama model warm-up.")


def start_background_warmup():
    """Start one daemon warm-up thread without delaying the interface."""
    global _warmup_thread
    with _warmup_lock:
        if _warmup_thread is not None and _warmup_thread.is_alive():
            return _warmup_thread
        _warmup_thread = threading.Thread(
            target=_warmup_worker,
            name="ALFRED-Ollama-Warmup",
            daemon=True,
        )
        _warmup_thread.start()
        return _warmup_thread
