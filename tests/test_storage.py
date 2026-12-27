import sqlite3
from pathlib import Path

from core import storage


def test_migrate_sqlite_database_preserves_original_and_data(tmp_path):
    legacy = tmp_path / "legacy.db"
    destination = tmp_path / "data" / "memory.db"
    with sqlite3.connect(legacy) as connection:
        connection.execute("CREATE TABLE saved (value TEXT NOT NULL)")
        connection.execute("INSERT INTO saved (value) VALUES (?)", ("keep this",))

    assert storage.migrate_sqlite_database(legacy, destination) is True
    assert legacy.is_file()
    with sqlite3.connect(destination) as connection:
        assert connection.execute("PRAGMA integrity_check").fetchone() == ("ok",)
        assert connection.execute("SELECT value FROM saved").fetchone() == ("keep this",)

    # A second call must not overwrite the new database or repeat the copy.
    with sqlite3.connect(destination) as connection:
        connection.execute("INSERT INTO saved (value) VALUES (?)", ("new record",))
    assert storage.migrate_sqlite_database(legacy, destination) is False
    with sqlite3.connect(destination) as connection:
        assert connection.execute("SELECT COUNT(*) FROM saved").fetchone()[0] == 2


def test_default_alfred_data_directory_is_inside_project(monkeypatch):
    monkeypatch.delenv("ALFRED_DATA_DIR", raising=False)

    assert storage.data_directory() == storage.PROJECT_ROOT / "data"


def test_configured_storage_paths_stay_inside_alfred(tmp_path, monkeypatch):
    root = tmp_path / "ALFRED" / "data"
    monkeypatch.setenv("ALFRED_DATA_DIR", str(root))
    monkeypatch.delenv("OLLAMA_MODELS", raising=False)

    configured = storage.configure_storage()

    assert configured == root
    assert Path(__import__("os").environ["HF_HOME"]) == root / "cache" / "huggingface"
    assert Path(__import__("os").environ["HF_HUB_CACHE"]) == root / "cache" / "huggingface" / "hub"
    assert Path(__import__("os").environ["TORCH_HOME"]) == root / "cache" / "torch"
    assert Path(__import__("os").environ["TEMP"]) == root / "temp"
    assert "OLLAMA_MODELS" not in __import__("os").environ
    assert (root / "cache" / "huggingface").is_dir()
