import pytest

from computer import screen_vision


class FakeOCR:
    class Output:
        DICT = "dict"

    def __init__(self, data):
        self.data = data
        self.calls = []

    def image_to_data(self, image, lang, output_type, config):
        self.calls.append((image, lang, output_type, config))
        return self.data


def sample_data():
    return {
        "text": ["", "Save", "now", "Cancel"],
        "conf": ["-1", "95.5", "90", "88"],
        "left": [0, "100", "150", "220"],
        "top": [0, "50", "50", "50"],
        "width": [0, "40", "30", "60"],
        "height": [0, "20", "20", "20"],
        "block_num": [0, "1", "1", "1"],
        "par_num": [0, "1", "1", "1"],
        "line_num": [0, "1", "1", "2"],
    }


def test_read_text_from_image_returns_word_positions_and_line_ids(monkeypatch):
    engine = FakeOCR(sample_data())
    monkeypatch.setattr(screen_vision, "_get_ocr_engine", lambda: engine)

    results = screen_vision.read_text_from_image("fake-image")

    assert results[0]["text"] == "Save"
    assert results[0]["center_x"] == 120
    assert results[0]["center_y"] == 60
    assert results[0]["block_num"] == 1
    assert results[0]["paragraph_num"] == 1
    assert results[0]["line_num"] == 1
    assert engine.calls[0] == ("fake-image", "eng", "dict", "--psm 3")


def test_read_text_from_image_filters_low_confidence(monkeypatch):
    monkeypatch.setattr(screen_vision, "_get_ocr_engine", lambda: FakeOCR(sample_data()))
    results = screen_vision.read_text_from_image("image", min_confidence=92)
    assert [word["text"] for word in results] == ["Save"]


@pytest.mark.parametrize("confidence", [-1, 101, True])
def test_read_text_from_image_rejects_invalid_confidence(confidence):
    with pytest.raises(screen_vision.ScreenVisionError):
        screen_vision.read_text_from_image("image", min_confidence=confidence)


def test_read_text_from_image_rejects_missing_image():
    with pytest.raises(screen_vision.ScreenVisionError):
        screen_vision.read_text_from_image(None)


def test_read_text_from_image_rejects_empty_language():
    with pytest.raises(screen_vision.ScreenVisionError):
        screen_vision.read_text_from_image("image", language=" ")


def test_group_words_into_lines_combines_words_and_boxes():
    monkeypatch_words = [
        {"text": "Save", "confidence": 90, "left": 100, "top": 50, "width": 40, "height": 20,
         "block_num": 1, "paragraph_num": 1, "line_num": 1},
        {"text": "now", "confidence": 80, "left": 150, "top": 52, "width": 30, "height": 18,
         "block_num": 1, "paragraph_num": 1, "line_num": 1},
    ]
    result = screen_vision.group_words_into_lines(monkeypatch_words)
    assert result == [{
        "text": "Save now", "confidence": 85.0, "left": 100, "top": 50,
        "width": 80, "height": 20, "center_x": 140, "center_y": 60,
        "word_count": 2, "block_num": 1, "paragraph_num": 1, "line_num": 1,
    }]


def test_capture_region_rejects_invalid_dimensions():
    with pytest.raises(screen_vision.ScreenVisionError):
        screen_vision.capture_screen_region((10, 10, 0, 20))


def test_capture_region_rejects_region_outside_screen(monkeypatch):
    class FakeGUI:
        def size(self):
            return (100, 100)

    monkeypatch.setattr("computer.desktop_control._get_pyautogui", lambda: FakeGUI())
    with pytest.raises(screen_vision.ScreenVisionError):
        screen_vision.capture_screen_region((90, 90, 20, 20))


def test_find_text_on_screen_matches_phrase_across_words(monkeypatch):
    line = {"text": "Save changes", "left": 10, "top": 20, "width": 100, "height": 20}
    monkeypatch.setattr(
        screen_vision, "read_screen_layout",
        lambda **kwargs: {"words": [], "lines": [line]},
    )
    assert screen_vision.find_text_on_screen("SAVE   changes") == [line]


def test_find_text_on_screen_rejects_empty_query():
    with pytest.raises(screen_vision.ScreenVisionError):
        screen_vision.find_text_on_screen(" ")


def test_group_words_into_lines_rejects_malformed_word():
    with pytest.raises(screen_vision.ScreenVisionError):
        screen_vision.group_words_into_lines([{"text": "missing geometry"}])


def test_read_text_from_image_supports_sparse_screen_mode_and_preprocessing(monkeypatch):
    engine = FakeOCR(sample_data())
    prepared = object()
    calls = []
    monkeypatch.setattr(screen_vision, "_get_ocr_engine", lambda: engine)
    monkeypatch.setattr(
        screen_vision, "_prepare_ocr_image",
        lambda image, scale_factor: calls.append((image, scale_factor)) or prepared,
    )
    screen_vision.read_text_from_image("original", psm=11, scale_factor=2.0)
    assert calls == [("original", 2.0)]
    assert engine.calls[0] == (prepared, "eng", "dict", "--psm 11")


@pytest.mark.parametrize("psm", [-1, 14, True, "3"])
def test_read_text_from_image_rejects_invalid_page_segmentation_mode(psm):
    with pytest.raises(screen_vision.ScreenVisionError):
        screen_vision.read_text_from_image("image", psm=psm)


@pytest.mark.parametrize("scale_factor", [0.5, 3.1, True, float("nan")])
def test_read_text_from_image_rejects_invalid_scale_factor(scale_factor):
    with pytest.raises(screen_vision.ScreenVisionError):
        screen_vision.read_text_from_image("image", scale_factor=scale_factor)


def test_read_text_from_image_can_disable_preprocessing(monkeypatch):
    engine = FakeOCR(sample_data())
    monkeypatch.setattr(screen_vision, "_get_ocr_engine", lambda: engine)
    monkeypatch.setattr(
        screen_vision, "_prepare_ocr_image",
        lambda *_args: pytest.fail("preprocessing should have been disabled"),
    )
    screen_vision.read_text_from_image("original", preprocess=False)
    assert engine.calls[0][0] == "original"


def test_read_screen_layout_from_image_includes_text_and_confidence(monkeypatch):
    words = [
        {"text": "Hello", "confidence": 90, "left": 10, "top": 20, "width": 30,
         "height": 12, "block_num": 1, "paragraph_num": 1, "line_num": 1},
        {"text": "ALFRED", "confidence": 80, "left": 45, "top": 20, "width": 45,
         "height": 12, "block_num": 1, "paragraph_num": 1, "line_num": 1},
    ]
    monkeypatch.setattr(screen_vision, "read_text_from_image", lambda *_a, **_k: words)
    class SizedImage:
        size = (1920, 1080)
    result = screen_vision.read_screen_layout_from_image(SizedImage())
    assert result["text"] == "Hello ALFRED"
    assert result["word_count"] == 2
    assert result["line_count"] == 1
    assert result["average_confidence"] == 85.0
    assert result["image_size"] == {"width": 1920, "height": 1080}


def test_find_text_on_screen_can_limit_capture_to_a_region(monkeypatch):
    calls = []
    line = {"text": "Save changes", "left": 10, "top": 20, "width": 100, "height": 20}
    monkeypatch.setattr(
        screen_vision, "read_screen_layout",
        lambda **kwargs: calls.append(kwargs) or {"words": [], "lines": [line]},
    )
    result = screen_vision.find_text_on_screen("Save", region=(10, 20, 300, 200))
    assert result == [line]
    assert calls[0]["region"] == (10, 20, 300, 200)


def test_read_text_from_image_restores_original_coordinates_after_scaling(monkeypatch):
    class OriginalImage:
        size = (200, 100)

    class EnlargedImage:
        size = (300, 150)

    engine = FakeOCR(sample_data())
    monkeypatch.setattr(screen_vision, "_get_ocr_engine", lambda: engine)
    monkeypatch.setattr(
        screen_vision, "_prepare_ocr_image", lambda *_args: EnlargedImage()
    )

    result = screen_vision.read_text_from_image(
        OriginalImage(), coordinate_offset=(10, 20)
    )

    save_word = result[0]
    assert save_word["left"] == 77
    assert save_word["top"] == 53
    assert save_word["width"] == 27
    assert save_word["height"] == 13
    assert save_word["center_x"] == 90
    assert save_word["center_y"] == 59


@pytest.mark.parametrize("offset", [(-1, 0), (0, True), (0,), "10,20"])
def test_read_text_from_image_rejects_invalid_coordinate_offset(offset):
    with pytest.raises(screen_vision.ScreenVisionError):
        screen_vision.read_text_from_image("image", coordinate_offset=offset)


def test_read_screen_layout_translates_cropped_region_to_screen_coordinates(monkeypatch):
    image = object()
    calls = []
    monkeypatch.setattr(
        screen_vision, "capture_screen_region", lambda region: image
    )
    monkeypatch.setattr(
        screen_vision,
        "read_screen_layout_from_image",
        lambda captured, **kwargs: calls.append(kwargs) or {"lines": []},
    )

    screen_vision.read_screen_layout(region=(120, 80, 400, 300))

    assert calls[0]["coordinate_offset"] == (120, 80)
