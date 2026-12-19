import main as main_module


def run_commands(monkeypatch, commands):
    iterator = iter(commands)
    monkeypatch.setattr("builtins.input", lambda _prompt: next(iterator))


def test_read_screen_command_prints_ocr_lines(monkeypatch, capsys):
    run_commands(monkeypatch, ["read screen", "exit"])
    monkeypatch.setattr(
        "computer.screen_vision.read_screen_layout",
        lambda: {
            "word_count": 3,
            "line_count": 1,
            "words": [],
            "lines": [{"left": 12, "top": 34, "confidence": 96.5, "text": "Save changes"}],
        },
    )
    main_module.main()
    output = capsys.readouterr().out
    assert "Save changes" in output
    assert "12, 34" in output


def test_read_screen_command_handles_empty_screen(monkeypatch, capsys):
    run_commands(monkeypatch, ["read screen", "exit"])
    monkeypatch.setattr(
        "computer.screen_vision.read_screen_layout",
        lambda: {"word_count": 0, "line_count": 0, "words": [], "lines": []},
    )
    main_module.main()
    assert "couldn't detect readable text" in capsys.readouterr().out


def test_find_text_command_reports_locations(monkeypatch, capsys):
    run_commands(monkeypatch, ["find text Save changes", "exit"])
    calls = []
    monkeypatch.setattr(
        "computer.screen_vision.find_text_on_screen",
        lambda phrase: calls.append(phrase) or [
            {"left": 12, "top": 34, "width": 90, "height": 20, "text": "Save changes"}
        ],
    )
    main_module.main()
    output = capsys.readouterr().out
    assert calls == ["Save changes"]
    assert "90x20" in output


def test_find_text_command_rejects_empty_phrase(monkeypatch, capsys):
    run_commands(monkeypatch, ["find text ", "exit"])
    main_module.main()
    assert "Tell me which text to find" in capsys.readouterr().out
