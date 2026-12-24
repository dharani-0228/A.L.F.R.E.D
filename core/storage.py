"""Central storage paths for all ALFRED-owned runtime data.

By default, runtime data lives inside the repository's data/ directory. Set
ALFRED_DATA_DIR only when an alternate ALFRED-owned location is intentional.
"""
from __future__ import annotations

import os
import tempfile
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent


def data_directory() -> Path:
    configured = os.getenv("ALFRED_DATA_DIR", "").strip()
    return Path(configured).expanduser().resolve() if configured else PROJECT_ROOT / "data"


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
