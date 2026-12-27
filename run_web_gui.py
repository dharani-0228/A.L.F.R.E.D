"""Launch ALFRED's graphical interface.

On Windows, always use the native Tkinter shell because pywebview does not
support a reliably transparent floating window on that platform. The
ALFRED_USE_WEBVIEW environment flag is ignored on Windows to prevent a white
square from appearing around the floating orb.

On macOS and Linux, the web-rendered interface remains the default.
"""
import logging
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
    if sys.platform == "win32":
        if use_webview:
            logging.getLogger(__name__).warning(
                "Ignoring ALFRED_USE_WEBVIEW=1 on Windows: pywebview cannot "
                "provide the transparent floating orb. Using native Tkinter."
            )
        launch_native()
        return

    launch()


if __name__ == "__main__":
    main()
