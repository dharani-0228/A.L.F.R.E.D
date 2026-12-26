import pytest

from computer import screen_understanding, visual_detection


def test_understand_screen_combines_local_layers(monkeypatch):
    image = object()
    ocr_options = {}

    def fake_ocr(captured, **kwargs):
        ocr_options.update(kwargs)
        return [{"text": "Save", "left": 1}]

    monkeypatch.setattr("computer.desktop_control.capture_screen", lambda: image)
    monkeypatch.setattr(
        "computer.screen_vision.read_text_from_image", fake_ocr
    )
    monkeypatch.setattr(
        "computer.screen_vision.group_words_into_lines",
        lambda words: [{"text": "Save changes", "left": 1, "top": 2}],
    )
    monkeypatch.setattr(
        "computer.visual_detection.find_template_in_image",
        lambda captured, name: {
            "found": name == "save.png", "template": name,
            "confidence": 0.95, "center": {"x": 10, "y": 20},
        },
    )
    monkeypatch.setattr(visual_detection, "TEMPLATE_DIRECTORY", __import__("pathlib").Path("computer/templates"))
    monkeypatch.setattr(visual_detection, "_ALLOWED_IMAGE_EXTENSIONS", {".png"})
    monkeypatch.setattr(
        "computer.ui_inspection.inspect_window",
        lambda max_controls: {
            "window": "Editor", "control_count": 1,
            "controls": [{"name": "Save", "control_type": "Button"}],
            "truncated": False,
        },
    )

    # Supply a deterministic template listing without relying on local files.
    class FakePath:
        name = "save.png"
        suffix = ".png"

        def is_file(self):
            return True

    class FakeDirectory:
        def is_dir(self):
            return True

        def iterdir(self):
            return [FakePath()]

    monkeypatch.setattr("computer.visual_detection.TEMPLATE_DIRECTORY", FakeDirectory())

    result = screen_understanding.understand_screen()

    assert result["screenshot_available"] is True
    assert ocr_options == {"min_confidence": 35, "psm": 11}
    assert result["ocr"]["lines"][0]["text"] == "Save changes"
    assert result["window"]["window"] == "Editor"
    assert result["icons"]["matches"][0]["template"] == "save.png"


def test_understand_screen_keeps_ui_result_when_capture_fails(monkeypatch):
    def fail_capture():
        raise RuntimeError("display unavailable")

    monkeypatch.setattr("computer.desktop_control.capture_screen", fail_capture)
    monkeypatch.setattr(
        "computer.ui_inspection.inspect_window",
        lambda max_controls: {
            "window": "Calculator", "control_count": 0,
            "controls": [], "truncated": False,
        },
    )

    result = screen_understanding.understand_screen()

    assert result["screenshot_available"] is False
    assert result["ocr"]["status"] == "error"
    assert result["icons"]["status"] == "error"
    assert result["window"]["window"] == "Calculator"


def test_understand_screen_reports_ocr_failure_but_keeps_other_layers(monkeypatch):
    monkeypatch.setattr("computer.desktop_control.capture_screen", lambda: object())

    def fail_ocr(image, **_kwargs):
        raise RuntimeError("Tesseract unavailable")

    monkeypatch.setattr("computer.screen_vision.read_text_from_image", fail_ocr)
    monkeypatch.setattr(visual_detection, "TEMPLATE_DIRECTORY", __import__("pathlib").Path("missing-template-folder"))
    monkeypatch.setattr(
        "computer.ui_inspection.inspect_window",
        lambda max_controls: {
            "window": "Browser", "control_count": 0,
            "controls": [], "truncated": False,
        },
    )

    result = screen_understanding.understand_screen()

    assert result["ocr"]["status"] == "error"
    assert result["icons"]["status"] == "no_templates"
    assert result["window"]["window"] == "Browser"


@pytest.mark.parametrize("kwargs", [
    {"max_lines": 0}, {"max_lines": 201}, {"max_controls": 0},
    {"max_controls": 201}, {"max_lines": True},
])
def test_understand_screen_rejects_invalid_limits(kwargs):
    with pytest.raises(ValueError):
        screen_understanding.understand_screen(**kwargs)


def test_understand_screen_includes_ocr_confidence_text_and_image_size(monkeypatch):
    image = type("Image", (), {"size": (1600, 900)})()
    words = [{"text": "Open", "confidence": 90}, {"text": "file", "confidence": 80}]
    monkeypatch.setattr("computer.desktop_control.capture_screen", lambda: image)
    monkeypatch.setattr("computer.screen_vision.read_text_from_image", lambda captured, **_kwargs: words)
    monkeypatch.setattr(
        "computer.screen_vision.group_words_into_lines",
        lambda items: [{"text": "Open file", "left": 10, "top": 20}],
    )
    monkeypatch.setattr(
        visual_detection, "TEMPLATE_DIRECTORY",
        __import__("pathlib").Path("missing-template-folder")
    )
    monkeypatch.setattr(
        "computer.ui_inspection.inspect_window",
        lambda max_controls: {
            "window": "Editor", "control_count": 0,
            "controls": [], "truncated": False,
        },
    )
    result = screen_understanding.understand_screen()
    assert result["ocr"]["average_confidence"] == 85.0
    assert result["ocr"]["text"] == "Open file"
    assert result["ocr"]["image_size"] == {"width": 1600, "height": 900}


@pytest.mark.parametrize("limit", [0, 101, True])
def test_understand_screen_rejects_invalid_template_limit(limit):
    with pytest.raises(ValueError):
        screen_understanding.understand_screen(max_templates=limit)
