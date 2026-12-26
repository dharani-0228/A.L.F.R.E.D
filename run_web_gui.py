"""Launch ALFRED's web-rendered desktop interface (real glow/blur/animation).

Run from the project folder with: python run_web_gui.py
Requires pywebview: python -m pip install -r requirements-desktop.txt

The Tkinter interface remains available through: python run_gui.py
The terminal interface remains available through: python main.py
"""

from interface.web_ui import launch


if __name__ == "__main__":
    launch()
