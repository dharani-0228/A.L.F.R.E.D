from interface.desktop_ui import format_memory_records, format_screen_report


def test_format_screen_report_includes_all_local_layers():
    report = {
        "ocr": {
            "status": "ok", "word_count": 3, "line_count": 1,
            "lines": [{"left": 12, "top": 24, "text": "Save changes"}],
        },
        "window": {
            "status": "ok", "window": "Editor", "control_count": 1,
            "controls": [{"control_type": "Button", "name": "Save", "enabled": True}],
        },
        "icons": {
            "status": "ok", "templates_checked": 1,
            "matches": [{
                "template": "save.png", "confidence": 0.95,
                "center": {"x": 100, "y": 200},
            }],
        },
    }

    output = format_screen_report(report)

    assert "Save changes" in output
    assert "Editor" in output
    assert "Button: Save" in output
    assert "save.png" in output
    assert "No screen content was sent to an AI service." in output
    assert "Read-only inspection" in output


def test_format_screen_report_handles_unavailable_layers():
    output = format_screen_report({
        "ocr": {"status": "error", "error": "Tesseract missing"},
        "window": {"status": "error", "error": "UIA unavailable"},
        "icons": {"status": "no_templates", "templates_checked": 0, "matches": []},
    })

    assert "Tesseract missing" in output
    assert "UIA unavailable" in output
    assert "no_templates" in output


def test_format_memory_records_handles_empty_and_populated_records():
    assert format_memory_records([]) == "Your local memory is currently empty."

    output = format_memory_records([
        (7, "Use beginner-friendly explanations", "2026-12-19", "preference")
    ])

    assert "#7" in output
    assert "PREFERENCE" in output
    assert "beginner-friendly" in output
