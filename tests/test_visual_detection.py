import sys
from types import SimpleNamespace

import pytest

from computer import visual_detection


class FakeImage:
    size = (100, 80)

    def convert(self, mode):
        assert mode == "RGB"
        return self


class FakeArray:
    shape = (80, 100, 3)


class FakeCV2:
    IMREAD_GRAYSCALE = 0
    COLOR_RGB2GRAY = 1
    TM_CCOEFF_NORMED = 2

    def __init__(self, score=0.95, location=(10, 20), template_shape=(16, 12)):
        self.score = score
        self.location = location
        self.template_shape = template_shape

    def imread(self, path, flags):
        assert flags == self.IMREAD_GRAYSCALE
        return SimpleNamespace(shape=self.template_shape)

    def cvtColor(self, image, conversion):
        assert conversion == self.COLOR_RGB2GRAY
        return image

    def matchTemplate(self, image, template, method):
        assert method == self.TM_CCOEFF_NORMED
        return "scores"

    def minMaxLoc(self, scores):
        return (0.1, self.score, (0, 0), self.location)


def install_fake_vision(monkeypatch, cv2):
    monkeypatch.setattr(visual_detection, "_load_dependencies", lambda: (cv2, SimpleNamespace(asarray=lambda image: FakeArray())))


def install_template_directory(monkeypatch, tmp_path):
    templates = tmp_path / "templates"
    templates.mkdir()
    (templates / "save.png").write_bytes(b"fake image")
    monkeypatch.setattr(visual_detection, "TEMPLATE_DIRECTORY", templates)
    return templates


def test_find_template_returns_screen_coordinates(monkeypatch, tmp_path):
    install_template_directory(monkeypatch, tmp_path)
    install_fake_vision(monkeypatch, FakeCV2(score=0.95, location=(10, 20)))

    result = visual_detection.find_template_in_image(
        FakeImage(), "save.png", threshold=0.9, region_offset=(100, 50)
    )

    assert result["found"] is True
    assert result["confidence"] == 0.95
    assert result["bounds"] == {"left": 110, "top": 70, "width": 12, "height": 16}
    assert result["center"] == {"x": 116, "y": 78}


def test_find_template_reports_below_threshold_without_coordinates(monkeypatch, tmp_path):
    install_template_directory(monkeypatch, tmp_path)
    install_fake_vision(monkeypatch, FakeCV2(score=0.6))

    result = visual_detection.find_template_in_image(FakeImage(), "save.png", threshold=0.9)

    assert result["found"] is False
    assert result["bounds"] is None
    assert result["center"] is None


@pytest.mark.parametrize("threshold", [-0.1, 1.1, True, float("nan")])
def test_find_template_rejects_invalid_threshold(threshold):
    with pytest.raises(visual_detection.VisualDetectionError):
        visual_detection.find_template_in_image(FakeImage(), "save.png", threshold=threshold)


@pytest.mark.parametrize("name", ["../secret.png", "folder/save.png", "bad.gif", ""])
def test_find_template_rejects_unsafe_or_invalid_names(name, monkeypatch, tmp_path):
    install_template_directory(monkeypatch, tmp_path)
    with pytest.raises(visual_detection.VisualDetectionError):
        visual_detection.find_template_in_image(FakeImage(), name)


def test_find_template_rejects_missing_reference(monkeypatch, tmp_path):
    install_template_directory(monkeypatch, tmp_path)
    with pytest.raises(visual_detection.VisualDetectionError):
        visual_detection.find_template_in_image(FakeImage(), "missing.png")


def test_find_template_rejects_reference_larger_than_screen(monkeypatch, tmp_path):
    install_template_directory(monkeypatch, tmp_path)
    install_fake_vision(monkeypatch, FakeCV2(template_shape=(120, 120)))
    with pytest.raises(visual_detection.VisualDetectionError):
        visual_detection.find_template_in_image(FakeImage(), "save.png")


def test_find_template_rejects_invalid_region_offset(monkeypatch, tmp_path):
    install_template_directory(monkeypatch, tmp_path)
    with pytest.raises(visual_detection.VisualDetectionError):
        visual_detection.find_template_in_image(FakeImage(), "save.png", region_offset=(-1, 0))


def test_find_template_on_screen_uses_region_capture(monkeypatch):
    captured = []
    monkeypatch.setattr(
        "computer.screen_vision.capture_screen_region",
        lambda region: captured.append(region) or FakeImage(),
    )
    monkeypatch.setattr(
        visual_detection,
        "find_template_in_image",
        lambda image, name, threshold, region_offset: {
            "found": True, "region_offset": region_offset
        },
    )

    result = visual_detection.find_template_on_screen("save.png", region=(20, 30, 40, 40))

    assert captured == [(20, 30, 40, 40)]
    assert result["region_offset"] == (20, 30)
