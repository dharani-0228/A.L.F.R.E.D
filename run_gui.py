"""Launch ALFRED's compact orb and chat-first workspace.

Run from the project folder with: python run_gui.py
The terminal interface remains available through: python main.py
"""
import core.storage  # noqa: F401  # Configure ALFRED-owned paths before other imports.

from ai_engine.ollama_startup import start_background_warmup
from core.logging_config import configure_logging
from interface.orb_workspace import launch


if __name__ == "__main__":
    configure_logging()
    start_background_warmup()
    launch()
