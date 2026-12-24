"""Launch ALFRED's graphical desktop interface.

Run from the project folder with: python run_gui.py
The terminal interface remains available through: python main.py
"""
import core.storage  # Configure ALFRED-owned data paths before other services load.

from ai_engine.ollama_startup import start_background_warmup
from core.logging_config import configure_logging
from interface.desktop_ui import launch


if __name__ == "__main__":
    configure_logging()
    start_background_warmup()
    launch()
