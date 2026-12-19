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


@pytest.fixture
def fake_gui(monkeypatch):
    gui = FakePyAutoGUI()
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


def test_failsafe_is_enabled_when_dependency_loads(monkeypatch):
    gui = FakePyAutoGUI()
    monkeypatch.setitem(__import__("sys").modules, "pyautogui", gui)
    assert desktop_control._get_pyautogui() is gui
    assert gui.FAILSAFE is True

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

