"""Central storage paths for all ALFRED-owned runtime data.

By default, runtime data lives inside the repository's data/ directory. Set
ALFRED_DATA_DIR only when an alternate ALFRED-owned location is intentional.
"""
from __future__ import annotations

import os
import sqlite3
import tempfile
import threading
from pathlib import Path


_PROJECT_ROOT = Path(__file__).resolve().parent.parent
_SQLITE_MIGRATION_LOCK = threading.Lock()


def migrate_sqlite_database(source: Path, destination: Path) -> bool:
    """Safely copy a legacy SQLite database to the central data folder.

    SQLite's backup API includes committed WAL data. The destination is first
    built in a temporary file and atomically replaced into place. The original
    database is deliberately retained as a recoverable copy.
    """
    source = Path(source)
    destination = Path(destination)
    if source.resolve() == destination.resolve() or not source.is_file():
        return False

    destination.parent.mkdir(parents=True, exist_ok=True)
    with _SQLITE_MIGRATION_LOCK:
        if destination.exists():
            return False

        descriptor, temporary_name = tempfile.mkstemp(
            prefix=destination.name + ".",
            suffix=".migration",
            dir=str(destination.parent),
        )
        os.close(descriptor)
        temporary = Path(temporary_name)
        source_connection = None
        target_connection = None
        try:
            source_connection = sqlite3.connect(str(source), timeout=10)
            target_connection = sqlite3.connect(str(temporary), timeout=10)
            source_connection.backup(target_connection)
            integrity = target_connection.execute(
                "PRAGMA integrity_check"
            ).fetchone()
            if integrity != ("ok",):
                raise sqlite3.DatabaseError(
                    f"Legacy database integrity check failed: {integrity!r}"
                )
            target_connection.close()
            target_connection = None
            source_connection.close()
            source_connection = None
            try:
                # A hard-link creates the destination only if it is still
                # absent, even when another ALFRED process migrates in parallel.
                os.link(temporary, destination)
            except FileExistsError:
                return False
            except OSError:
                # Some filesystems do not support hard links. Recheck before
                # the atomic replace fallback.
                if destination.exists():
                    return False
                os.replace(temporary, destination)
            return True
        finally:
            if target_connection is not None:
                target_connection.close()
            if source_connection is not None:
                source_connection.close()
            temporary.unlink(missing_ok=True)


def data_directory() -> Path:
    configured = os.getenv("ALFRED_DATA_DIR", "").strip()
    return Path(configured).expanduser().resolve() if configured else _PROJECT_ROOT / "data"


def configure_storage() -> Path:
    """Pin ALFRED model caches and temporary files to its own data directory."""
    root = data_directory()
    paths = {
        "ALFRED_DATA_DIR": root,
        "HF_HOME": root / "cache" / "huggingface",
        "HF_HUB_CACHE": root / "cache" / "huggingface" / "hub",
        "HUGGINGFACE_HUB_CACHE": root / "cache" / "huggingface" / "hub",
        "TRANSFORMERS_CACHE": root / "cache" / "huggingface" / "transformers",
        "TORCH_HOME": root / "cache" / "torch",
        "XDG_CACHE_HOME": root / "cache" / "xdg",
        "TEMP": root / "temp",
        "TMP": root / "temp",
    }
    # Ollama is separately installed; preserve its normal Windows model location.
    os.environ.pop("OLLAMA_MODELS", None)
    for name, value in paths.items():
        os.environ[name] = str(value)
    for value in paths.values():
        Path(value).mkdir(parents=True, exist_ok=True)
    tempfile.tempdir = str(root / "temp")
    return root


# Apply storage locations as soon as the bootstrap module is imported.
configure_storage()
