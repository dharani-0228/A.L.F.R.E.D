import queue

from interface.desktop_ui import AlfredDesktopApp, format_memory_records, format_screen_report, mode_notice


def test_format_screen_report_is_clean_and_includes_local_status():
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

    assert "3 words across 1 lines" in output
    assert "ACTIVE APPLICATION" in output
    assert "Editor" in output
    assert "save.png" in output
    assert "No screen content was sent to an AI service." in output
    assert "read-only inspection" in output
    assert "(12, 24)" not in output
    assert "enabled=True" not in output


def test_format_screen_report_hides_technical_errors():
    output = format_screen_report({
        "ocr": {"status": "error", "error": "Tesseract missing"},
        "window": {"status": "error", "error": "UIA unavailable"},
        "icons": {"status": "no_templates", "templates_checked": 0, "matches": []},
    })

    assert "couldn't read the screen text" in output
    assert "couldn't inspect the active application's controls" in output
    assert "No custom icon references have been added yet." in output
    assert "Tesseract missing" not in output
    assert "UIA unavailable" not in output


def test_format_memory_records_handles_empty_and_populated_records():
    assert format_memory_records([]) == "Your local memory is currently empty."

    output = format_memory_records([
        (7, "Use beginner-friendly explanations", "2026-12-19", "preference")
    ])

    assert "#7" in output
    assert "PREFERENCE" in output
    assert "beginner-friendly" in output


def test_open_file_command_is_not_misrouted_as_application(monkeypatch):
    app = object.__new__(AlfredDesktopApp)
    calls = []

    monkeypatch.setattr(
        "computer.file_access.open_file",
        lambda path: calls.append(("file", path)) or "Opening file.",
    )
    monkeypatch.setattr(
        "computer.app_discovery.open_discovered_application",
        lambda name: calls.append(("app", name)) or "Opening application.",
    )

    result = app._handle_command('open file "D:/Projects/report.txt"')

    assert result == "Opening file."
    assert calls == [("file", "D:/Projects/report.txt")]


def test_mode_command_queues_ui_change_without_touching_tk_from_worker():
    app = object.__new__(AlfredDesktopApp)
    app.messages = queue.Queue()

    result = app._handle_command("mode cloud", "auto")

    assert result == "CLOUD mode selected."
    assert app.messages.get_nowait() == ("mode", "cloud")


def test_mode_display_uses_mode_snapshot():
    app = object.__new__(AlfredDesktopApp)

    assert app._handle_command("mode", "local") == "Current AI mode: LOCAL."


def test_mode_notice_explains_local_and_cloud_routing():
    assert "Groq" in mode_notice("cloud")
    assert "not a guarantee" in mode_notice("auto")
    assert "Ollama" in mode_notice("local")
