"""Explicit-order desktop mouse and keyboard control for ALFRED.

This module performs only the specific interaction requested by the caller.
It does not interpret natural-language commands or run shell commands.
"""

from __future__ import annotations


class DesktopControlError(Exception):
    """Raised when a desktop interaction is invalid or unavailable."""


def _get_pyautogui():
    """Load the optional desktop-control dependency only when needed."""
    try:
        import pyautogui
    except ImportError as error:
        raise DesktopControlError(
            "Desktop control is not installed. Install it with: "
            "python -m pip install -r requirements-desktop.txt"
        ) from error

    # Keep PyAutoGUI's emergency corner stop enabled.
    pyautogui.FAILSAFE = True
    pyautogui.PAUSE = 0.1
    return pyautogui


def get_screen_size() -> tuple[int, int]:
    """Return the active screen width and height in pixels."""
    try:
        size = _get_pyautogui().size()
        return int(size.width), int(size.height)
    except DesktopControlError:
        raise
    except Exception as error:
        raise DesktopControlError(f"Could not read screen size: {error}") from error


def get_mouse_position() -> tuple[int, int]:
    """Return the current mouse pointer coordinates."""
    try:
        position = _get_pyautogui().position()
        return int(position.x), int(position.y)
    except DesktopControlError:
        raise
    except Exception as error:
        raise DesktopControlError(f"Could not read mouse position: {error}") from error


def capture_screen():
    """Capture the current screen and return a PIL image for later visual analysis.

    The image is returned in memory and is not automatically saved or uploaded.
    """
    try:
        return _get_pyautogui().screenshot()
    except DesktopControlError:
        raise
    except Exception as error:
        raise DesktopControlError(f"Screen capture failed: {error}") from error


def _validate_coordinates(x: int, y: int, pyautogui) -> tuple[int, int]:
    if isinstance(x, bool) or isinstance(y, bool) or not isinstance(x, int) or not isinstance(y, int):
        raise DesktopControlError("Screen coordinates must be whole numbers.")
    width, height = pyautogui.size()
    if not (0 <= x < width and 0 <= y < height):
        raise DesktopControlError(
            f"Coordinates must be inside the screen (0 to {width - 1}, 0 to {height - 1})."
        )
    return x, y


def click(x: int, y: int, clicks: int = 1) -> str:
    """Click at an explicitly supplied screen position."""
    if isinstance(clicks, bool) or not isinstance(clicks, int) or clicks not in (1, 2):
        raise DesktopControlError("Use one click or a double-click.")
    try:
        pyautogui = _get_pyautogui()
        x, y = _validate_coordinates(x, y, pyautogui)
        pyautogui.click(x=x, y=y, clicks=clicks)
        return f"Clicked at ({x}, {y})."
    except DesktopControlError:
        raise
    except Exception as error:
        raise DesktopControlError(f"Click failed: {error}") from error


def move_mouse(x: int, y: int) -> str:
    """Move the pointer to an explicitly supplied screen position."""
    try:
        pyautogui = _get_pyautogui()
        x, y = _validate_coordinates(x, y, pyautogui)
        pyautogui.moveTo(x, y)
        return f"Moved the pointer to ({x}, {y})."
    except DesktopControlError:
        raise
    except Exception as error:
        raise DesktopControlError(f"Mouse movement failed: {error}") from error


def drag_to(x: int, y: int, duration: float = 0.5) -> str:
    """Drag from the current pointer position to an explicitly supplied point."""
    if isinstance(duration, bool) or not isinstance(duration, (int, float)) or not 0.1 <= duration <= 5:
        raise DesktopControlError("Drag duration must be between 0.1 and 5 seconds.")
    try:
        pyautogui = _get_pyautogui()
        x, y = _validate_coordinates(x, y, pyautogui)
        pyautogui.dragTo(x, y, duration=duration, button="left")
        return f"Dragged to ({x}, {y})."
    except DesktopControlError:
        raise
    except Exception as error:
        raise DesktopControlError(f"Drag failed: {error}") from error


def type_text(text: str) -> str:
    """Type literal text; this function never interprets it as a command."""
    if not isinstance(text, str) or not text:
        raise DesktopControlError("Provide some text to type.")
    if len(text) > 5000:
        raise DesktopControlError("For safety, type at most 5,000 characters at a time.")
    try:
        _get_pyautogui().write(text, interval=0.01)
        return f"Typed {len(text)} character(s)."
    except DesktopControlError:
        raise
    except Exception as error:
        raise DesktopControlError(f"Typing failed: {error}") from error


def press_key(key: str) -> str:
    """Press one named keyboard key, such as enter, esc, or tab."""
    if not isinstance(key, str) or not key.strip() or len(key.strip()) > 30:
        raise DesktopControlError("Provide one valid key name.")
    try:
        _get_pyautogui().press(key.strip().lower())
        return f"Pressed {key.strip().lower()}."
    except DesktopControlError:
        raise
    except Exception as error:
        raise DesktopControlError(f"Key press failed: {error}") from error


def hotkey(*keys: str) -> str:
    """Press a keyboard shortcut in the supplied order."""
    if not 2 <= len(keys) <= 4 or any(
        not isinstance(key, str) or not key.strip() or len(key.strip()) > 30
        for key in keys
    ):
        raise DesktopControlError("Provide a shortcut containing 2 to 4 valid keys.")
    try:
        cleaned_keys = [key.strip().lower() for key in keys]
        _get_pyautogui().hotkey(*cleaned_keys)
        return "Pressed " + " + ".join(cleaned_keys) + "."
    except DesktopControlError:
        raise
    except Exception as error:
        raise DesktopControlError(f"Keyboard shortcut failed: {error}") from error


def scroll(amount: int) -> str:
    """Scroll vertically; positive values scroll up and negative values down."""
    if isinstance(amount, bool) or not isinstance(amount, int) or amount == 0:
        raise DesktopControlError("Scroll amount must be a non-zero whole number.")
    if abs(amount) > 20:
        raise DesktopControlError("A single scroll command is limited to 20 steps.")
    try:
        _get_pyautogui().scroll(amount)
        direction = "up" if amount > 0 else "down"
        return f"Scrolled {direction} {abs(amount)} step(s)."
    except DesktopControlError:
        raise
    except Exception as error:
        raise DesktopControlError(f"Scrolling failed: {error}") from error
