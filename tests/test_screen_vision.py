import pytest

from computer import screen_vision


class FakeOCR:
    class Output:
        DICT = "dict"

    def __init__(self, data):
        self.data = data
        self.calls = []

    def image_to_data(self, image, lang, output_type):
        self.calls.append((image, lang, output_type))
        return self.data


def sample_data():
    return {
        "text": ["", "Save", "Cancel"],
        "conf": ["-1", "95.5", "88"],
        "left": [0, "100", "220"],
        "top": [0, "50", "50"],
        "width": [0, "40", "60"],
        "height": [0, "20", "20"],
    }


def test_read_text_from_image_returns_word_positions(monkeypatch):
    engine = FakeOCR(sample_data())
    monkeypatch.setattr(screen_vision, "_get_ocr_engine", lambda: engine)

    results = screen_vision.read_text_from_image("fake-image")

    assert results == [
        {
            "text": "Save",
            "confidence": 95.5,
            "left": 100,
            "top": 50,
            "width": 40,
            "height": 20,
            "center_x": 120,
            "center_y": 60,
        },
        {
            "text": "Cancel",
            "confidence": 88.0,
            "left": 220,
            "top": 50,
            "width": 60,
            "height": 20,
            "center_x": 250,
            "center_y": 60,
        },
    ]


def test_read_text_from_image_rejects_missing_image():
    with pytest.raises(screen_vision.ScreenVisionError):
        screen_vision.read_text_from_image(None)


def test_read_text_from_image_rejects_empty_language():
    with pytest.raises(screen_vision.ScreenVisionError):
        screen_vision.read_text_from_image("image", language=" ")


def test_capture_region_rejects_invalid_dimensions(monkeypatch):
    with pytest.raises(screen_vision.ScreenVisionError):
        screen_vision._capture_region((10, 10, 0, 20))


def test_capture_region_rejects_region_outside_screen(monkeypatch):
    class FakeGUI:
        def size(self):
            return (100, 100)

    monkeypatch.setattr(
        "computer.desktop_control._get_pyautogui",
        lambda: FakeGUI(),
    )
    with pytest.raises(screen_vision.ScreenVisionError):
        screen_vision._capture_region((90, 90, 20, 20))


def test_find_text_on_screen_rejects_empty_query():
    with pytest.raises(screen_vision.ScreenVisionError):
        screen_vision.find_text_on_screen(" ")
