from computer.screen_explanation import (
    _readable_evidence,
    explain_screen,
)


def test_low_confidence_ocr_is_reported_without_model_guessing():
    report = {
        "ocr": {
            "status": "ok",
            "average_confidence": 32.0,
            "lines": [
                {"text": "ALFRED -- Personal AI", "confidence": 82.0},
                {"text": "garbled screen fragment", "confidence": 30.0},
            ],
        },
        "window": {
            "status": "ok",
            "window": "ALFRED - Personal AI",
            "controls": [
                {"name": "Minimize"},
                {"name": "Close"},
            ],
        },
    }

    answer = explain_screen(report)

    assert "ALFRED - Personal AI" in answer
    assert "could not be read reliably" in answer
    assert "Minimize, Close" in answer
    assert "I won't guess" in answer


def test_symbol_heavy_ocr_fragment_is_rejected():
    evidence = _readable_evidence({
        "ocr": {
            "status": "ok",
            "average_confidence": 85.0,
            "lines": [{"text": "---=Dk!", "confidence": 92.0}],
        },
        "window": {"status": "ok", "window": "Desktop", "controls": []},
    })

    assert evidence["lines"] == []
    assert evidence["rejected_lines"] == 1


def test_reliable_ocr_lines_are_kept_with_their_window_title():
    evidence = _readable_evidence({
        "ocr": {
            "status": "ok",
            "average_confidence": 91.0,
            "lines": [
                {"text": "Save changes", "confidence": 95.0},
                {"text": "Cancel", "confidence": 87.0},
            ],
        },
        "window": {"status": "ok", "window": "Text Editor", "controls": []},
    })

    assert evidence["window"] == "Text Editor"
    assert evidence["lines"] == ["Save changes", "Cancel"]
