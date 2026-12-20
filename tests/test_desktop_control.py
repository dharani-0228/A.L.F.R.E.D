import sys

import pytest

from computer import desktop_control


class FakeScreenSize:
    width = 1920
    height = 1080

    def __iter__(self):
        yield self.width
        yield self.height


class FakePyAutoGUI:
    FAILSAFE = False
    PAUSE = 0

    def __init__(self):
        self.actions = []

    def size(self):
        return FakeScreenSize()

    def position(self):
        return type("Position", (), {"x": 321, "y": 456})()

    def screenshot(self):
        return "fake-image"

    def click(self, **kwargs):
        self.actions.append(("click", kwargs))

    def moveTo(self, x, y):
        self.actions.append(("move", x, y))

    def dragTo(self, x, y, duration, button):
        self.actions.append(("drag", x, y, duration, button))

    def write(self, text, interval):
        self.actions.append(("write", text, interval))

    def press(self, key):
        self.actions.append(("press", key))

    def hotkey(self, *keys):
        self.actions.append(("hotkey", keys))

    def scroll(self, amount):
        self.actions.append(("scroll", amount))


class BrokenPyAutoGUI(FakePyAutoGUI):
    """A fake whose calls raise, to verify errors get wrapped as DesktopControlError.

    Real pyautogui can raise all sorts of things mid-action (no display
    available, OS permission errors, its own FailSafeException if the mouse
    hits a screen corner). ALFRED promises callers a clean DesktopControlError
    either way, but nothing exercised that translation before this file.
    """

    def __init__(self, error=RuntimeError("simulated backend failure")):
        super().__init__()
        self._error = error
        # get_screen_size() calls size() directly (there is no separate
        # coordinate-validation step to exercise first), so size() must be
        # able to either succeed (to let other actions validate coordinates)
        # or fail (to test get_screen_size's own error wrapping).
        self.fail_size = False

    def _raise(self, *_args, **_kwargs):
        raise self._error

    click = _raise
    moveTo = _raise
    dragTo = _raise
    write = _raise
    press = _raise
    hotkey = _raise
    scroll = _raise
    screenshot = _raise

    def size(self):
        if self.fail_size:
            raise self._error
        # Needed by _validate_coordinates before the "real" action is attempted.
        return FakeScreenSize()

    def position(self):
        raise self._error


@pytest.fixture
def fake_gui(monkeypatch):
    gui = FakePyAutoGUI()
    monkeypatch.setattr(desktop_control, "_get_pyautogui", lambda: gui)
    return gui


@pytest.fixture
def broken_gui(monkeypatch):
    gui = BrokenPyAutoGUI()
    monkeypatch.setattr(desktop_control, "_get_pyautogui", lambda: gui)
    return gui


def test_click_uses_requested_coordinates(fake_gui):
    result = desktop_control.click(250, 400)
    assert result == "Clicked at (250, 400)."
    assert fake_gui.actions == [("click", {"x": 250, "y": 400, "clicks": 1})]


def test_click_rejects_coordinates_outside_screen(fake_gui):
    with pytest.raises(desktop_control.DesktopControlError):
        desktop_control.click(1920, 400)


def test_click_rejects_non_integer_coordinates(fake_gui):
    with pytest.raises(desktop_control.DesktopControlError):
        desktop_control.click(10.5, 20)


def test_type_text_types_literal_content(fake_gui):
    result = desktop_control.type_text("Hello ALFRED")
    assert result == "Typed 12 character(s)."
    assert fake_gui.actions[0][0:2] == ("write", "Hello ALFRED")


def test_type_text_rejects_oversized_content(fake_gui):
    with pytest.raises(desktop_control.DesktopControlError):
        desktop_control.type_text("x" * 5001)


def test_hotkey_passes_keys_in_order(fake_gui):
    desktop_control.hotkey("ctrl", "shift", "esc")
    assert fake_gui.actions == [("hotkey", ("ctrl", "shift", "esc"))]


def test_scroll_is_limited(fake_gui):
    with pytest.raises(desktop_control.DesktopControlError):
        desktop_control.scroll(21)


def test_scroll_passes_valid_amount(fake_gui):
    desktop_control.scroll(-3)
    assert fake_gui.actions == [("scroll", -3)]


def test_failsafe_and_pause_are_set_when_dependency_loads(monkeypatch):
    gui = FakePyAutoGUI()
    gui.FAILSAFE = False  # start opposite of what _get_pyautogui must enforce
    gui.PAUSE = 0
    monkeypatch.setitem(sys.modules, "pyautogui", gui)
    assert desktop_control._get_pyautogui() is gui
    assert gui.FAILSAFE is True
    assert gui.PAUSE == 0.1


def test_get_pyautogui_raises_friendly_error_when_package_missing(monkeypatch):
    # Simulate the real situation for most users before they run
    # `pip install -r requirements-desktop.txt`: the pyautogui package
    # simply isn't importable.
    monkeypatch.setitem(sys.modules, "pyautogui", None)
    with pytest.raises(desktop_control.DesktopControlError) as excinfo:
        desktop_control._get_pyautogui()
    assert "requirements-desktop.txt" in str(excinfo.value)

def test_get_mouse_position(fake_gui):
    assert desktop_control.get_mouse_position() == (321, 456)


def test_capture_screen_returns_image(fake_gui):
    assert desktop_control.capture_screen() == "fake-image"


def test_drag_to_uses_left_button_and_validated_coordinates(fake_gui):
    result = desktop_control.drag_to(500, 600, duration=1)
    assert result == "Dragged to (500, 600)."
    assert fake_gui.actions == [("drag", 500, 600, 1, "left")]


def test_drag_to_rejects_excessive_duration(fake_gui):
    with pytest.raises(desktop_control.DesktopControlError):
        desktop_control.drag_to(500, 600, duration=6)


def test_drag_to_rejects_bool_duration(fake_gui):
    # bool is a subclass of int in Python, so True/False could otherwise
    # slip past an `isinstance(duration, (int, float))` check unnoticed.
    with pytest.raises(desktop_control.DesktopControlError):
        desktop_control.drag_to(500, 600, duration=True)


def test_drag_to_accepts_boundary_durations(fake_gui):
    desktop_control.drag_to(500, 600, duration=0.1)
    desktop_control.drag_to(500, 600, duration=5)
    assert [action[3] for action in fake_gui.actions] == [0.1, 5]


def test_get_screen_size_returns_width_and_height(fake_gui):
    assert desktop_control.get_screen_size() == (1920, 1080)


def test_get_screen_size_wraps_backend_errors(broken_gui):
    broken_gui.fail_size = True
    with pytest.raises(desktop_control.DesktopControlError, match="Could not read screen size"):
        desktop_control.get_screen_size()


def test_move_mouse_uses_requested_coordinates(fake_gui):
    result = desktop_control.move_mouse(100, 200)
    assert result == "Moved the pointer to (100, 200)."
    assert fake_gui.actions == [("move", 100, 200)]


def test_move_mouse_rejects_coordinates_outside_screen(fake_gui):
    with pytest.raises(desktop_control.DesktopControlError):
        desktop_control.move_mouse(-1, 200)


def test_move_mouse_wraps_backend_errors(broken_gui):
    with pytest.raises(desktop_control.DesktopControlError, match="Mouse movement failed"):
        desktop_control.move_mouse(100, 200)


def test_press_key_normalizes_and_presses_key(fake_gui):
    result = desktop_control.press_key("  ENTER  ")
    assert result == "Pressed enter."
    assert fake_gui.actions == [("press", "enter")]


def test_press_key_rejects_blank_key(fake_gui):
    with pytest.raises(desktop_control.DesktopControlError):
        desktop_control.press_key("   ")


def test_press_key_rejects_overly_long_key(fake_gui):
    with pytest.raises(desktop_control.DesktopControlError):
        desktop_control.press_key("x" * 31)


def test_press_key_wraps_backend_errors(broken_gui):
    with pytest.raises(desktop_control.DesktopControlError, match="Key press failed"):
        desktop_control.press_key("enter")


def test_click_rejects_bool_coordinates(fake_gui):
    with pytest.raises(desktop_control.DesktopControlError):
        desktop_control.click(True, 20)


def test_click_rejects_negative_coordinates(fake_gui):
    with pytest.raises(desktop_control.DesktopControlError):
        desktop_control.click(-1, 20)


def test_click_wraps_backend_errors(broken_gui):
    with pytest.raises(desktop_control.DesktopControlError, match="Click failed"):
        desktop_control.click(250, 400)


def test_hotkey_rejects_too_few_keys(fake_gui):
    with pytest.raises(desktop_control.DesktopControlError):
        desktop_control.hotkey("ctrl")


def test_hotkey_rejects_too_many_keys(fake_gui):
    with pytest.raises(desktop_control.DesktopControlError):
        desktop_control.hotkey("ctrl", "alt", "shift", "esc", "tab")


def test_hotkey_rejects_blank_key(fake_gui):
    with pytest.raises(desktop_control.DesktopControlError):
        desktop_control.hotkey("ctrl", "  ")


def test_hotkey_wraps_backend_errors(broken_gui):
    with pytest.raises(desktop_control.DesktopControlError, match="Keyboard shortcut failed"):
        desktop_control.hotkey("ctrl", "c")


def test_scroll_rejects_zero(fake_gui):
    with pytest.raises(desktop_control.DesktopControlError):
        desktop_control.scroll(0)


def test_scroll_accepts_boundary_amounts(fake_gui):
    desktop_control.scroll(20)
    desktop_control.scroll(-20)
    assert fake_gui.actions == [("scroll", 20), ("scroll", -20)]


def test_scroll_wraps_backend_errors(broken_gui):
    with pytest.raises(desktop_control.DesktopControlError, match="Scrolling failed"):
        desktop_control.scroll(5)


def test_type_text_accepts_exact_length_boundary(fake_gui):
    text = "x" * 5000
    result = desktop_control.type_text(text)
    assert result == "Typed 5000 character(s)."


def test_type_text_rejects_empty_string(fake_gui):
    with pytest.raises(desktop_control.DesktopControlError):
        desktop_control.type_text("")


def test_type_text_wraps_backend_errors(broken_gui):
    with pytest.raises(desktop_control.DesktopControlError, match="Typing failed"):
        desktop_control.type_text("hello")


def test_capture_screen_wraps_backend_errors(broken_gui):
    with pytest.raises(desktop_control.DesktopControlError, match="Screen capture failed"):
        desktop_control.capture_screen()


def test_get_mouse_position_wraps_backend_errors(broken_gui):
    with pytest.raises(desktop_control.DesktopControlError, match="Could not read mouse position"):
        desktop_control.get_mouse_position()


def test_drag_to_wraps_backend_errors(broken_gui):
    with pytest.raises(desktop_control.DesktopControlError, match="Drag failed"):
        desktop_control.drag_to(500, 600)

