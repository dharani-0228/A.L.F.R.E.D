import main as main_module


def run_commands(monkeypatch, commands):
    iterator = iter(commands)
    monkeypatch.setattr("builtins.input", lambda _prompt: next(iterator))


def test_find_icon_command_reports_match_without_clicking(monkeypatch, capsys):
    run_commands(monkeypatch, ["find icon save.png", "exit"])
    calls = []

    def fake_find(template_name):
        calls.append(template_name)
        return {
            "found": True,
            "template": template_name,
            "confidence": 0.95,
            "center": {"x": 120, "y": 240},
        }

    monkeypatch.setattr(main_module, "find_template_on_screen", fake_find)

    main_module.main()

    output = capsys.readouterr().out
    assert calls == ["save.png"]
    assert "at (120, 240)" in output
    assert "95%" in output


def test_find_icon_command_reports_no_reliable_match(monkeypatch, capsys):
    run_commands(monkeypatch, ["find icon save.png", "exit"])
    monkeypatch.setattr(
        main_module,
        "find_template_on_screen",
        lambda _name: {
            "found": False,
            "template": "save.png",
            "confidence": 0.42,
            "center": None,
        },
    )

    main_module.main()

    assert "couldn't find a reliable match" in capsys.readouterr().out
