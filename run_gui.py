"""Launch ALFRED's graphical desktop interface.

Run from the project folder with: python run_gui.py
The existing terminal interface remains available through: python main.py
"""

import threading

from ai_engine.ollama_startup import ensure_ollama
from interface.desktop_ui import launch


if __name__ == "__main__":
    # Start in the background so the interface can open immediately.
    threading.Thread(target=ensure_ollama, daemon=True).start()
    launch()
