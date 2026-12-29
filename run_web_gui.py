"""Launch ALFRED's web-rendered desktop interface (real glow/blur/animation).

Run from the project folder with: python run_web_gui.py
Requires pywebview: python -m pip install -r requirements-desktop.txt

The Tkinter interface remains available through: python run_gui.py
The terminal interface remains available through: python main.py
"""

import os
import sys
import traceback

from interface.web_ui import launch

_CRASH_LOG = os.path.join(os.path.dirname(os.path.abspath(__file__)), "alfred_web_ui_crash.log")


def _pause_if_console_might_close():
    """If this was launched by double-clicking (no args, frozen console),
    the window closes the instant the script ends - so any error printed
    above would flash and disappear before it can be read. Pausing here
    gives a person a chance to actually see it. Harmless when run from an
    already-open terminal: just press Enter.
    """
    try:
        input("\nPress Enter to close this window...")
    except Exception:
        pass


if __name__ == "__main__":
    print("Starting ALFRED web UI...", flush=True)
    try:
        launch()
    except BaseException:
        text = traceback.format_exc()
        print(text, file=sys.stderr, flush=True)
        try:
            with open(_CRASH_LOG, "w", encoding="utf-8") as handle:
                handle.write(text)
            print(f"(Full error also written to {_CRASH_LOG})", flush=True)
        except Exception:
            pass
        _pause_if_console_might_close()
        sys.exit(1)
    print("ALFRED window closed normally.", flush=True)
    _pause_if_console_might_close()
