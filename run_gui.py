"""Launch ALFRED's focused desktop workspace."""
import logging
from interface.desktop_ui import launch

def main() -> None:
    logging.basicConfig(level=logging.INFO)
    launch()

if __name__ == "__main__":
    main()
