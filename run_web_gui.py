"""Launch ALFRED's web-rendered desktop interface.

Run from the project folder with: python run_web_gui.py
The native Tkinter orb remains available through: python run_gui.py.
"""
import core.storage  # noqa: F401  # Configure ALFRED-owned paths first.

from ai_engine.ollama_startup import start_background_warmup
from core.logging_config import configure_logging
from interface.web_ui import launch


if __name__ == "__main__":
    configure_logging()
    start_background_warmup()
    launch()
