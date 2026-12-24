from pathlib import Path

from core import storage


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
