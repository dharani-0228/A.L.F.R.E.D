"""Launch ALFRED's graphical interface.

On Windows, use the native Tkinter shell by default because it supports the
true transparent, click-to-expand floating orb required by ALFRED. Set
ALFRED_USE_WEBVIEW=1 to explicitly launch the optional pywebview interface.

On macOS and Linux, the web-rendered interface remains the default.
"""
import os
import sys

import core.storage  # noqa: F401  # Configure ALFRED-owned paths first.

from ai_engine.ollama_startup import start_background_warmup
from core.logging_config import configure_logging
from interface.desktop_ui import launch as launch_native
from interface.web_ui import launch


def main() -> None:
    configure_logging()
    start_background_warmup()

    use_webview = os.getenv("ALFRED_USE_WEBVIEW", "").strip().casefold() in {
        "1", "true", "yes", "on",
    }
    if sys.platform == "win32" and not use_webview:
        launch_native()
    else:
        launch()


if __name__ == "__main__":
    main()
