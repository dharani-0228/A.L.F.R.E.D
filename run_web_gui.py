"""Launch ALFRED's graphical interface.

Windows uses the native Tk shell so the compact floating orb can use
transparent-window support. Other platforms retain the optional webview UI.
"""
import logging
import os
import sys

import core.storage  # noqa: F401  # Configure ALFRED-owned paths first.

from ai_engine.ollama_startup import start_background_warmup
from core.logging_config import configure_logging
from interface.orb_workspace import launch as launch_native
from interface.web_ui import launch


def main() -> None:
    configure_logging()
    start_background_warmup()

    use_webview = os.getenv("ALFRED_USE_WEBVIEW", "").strip().casefold() in {
        "1", "true", "yes", "on",
    }
    if sys.platform == "win32":
        if use_webview:
            logging.getLogger(__name__).info(
                "The Windows build uses the native ALFRED orb workspace."
            )
        launch_native()
        return

    launch()


if __name__ == "__main__":
    main()
