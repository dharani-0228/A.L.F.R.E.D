import main as main_module


def run_commands(monkeypatch, commands):
    iterator = iter(commands)
    monkeypatch.setattr("builtins.input", lambda _prompt: next(iterator))
    # Unit tests must not start a real Ollama warm-up process.
    monkeypatch.setattr(main_module, "start_background_warmup", lambda: None)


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


def test_empty_file_and_icon_commands_prompt_for_missing_arguments(monkeypatch, capsys):
    run_commands(monkeypatch, [
        "find file",
        "read file",
        "open file",
        "find icon",
        "exit",
    ])
    monkeypatch.setattr(
        main_module,
        "respond_to_message",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(AssertionError("must not call AI")),
    )

    main_module.main()
    output = capsys.readouterr().out.lower()

    assert "part of a file name" in output
    assert "full path" in output
    assert "exact name of the icon reference image" in output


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


def test_list_apps_command_uses_discovery_and_does_not_call_ai(monkeypatch, capsys):
    run_commands(monkeypatch, ["list apps", "exit"])
    calls = []
    monkeypatch.setattr(
        main_module,
        "discover_all_applications",
        lambda: calls.append("discover") or ["Calculator", "Notepad"],
    )
    monkeypatch.setattr(
        main_module,
        "respond_to_message",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(
            AssertionError("list apps must not be sent to AI")
        ),
    )

    main_module.main()

    output = capsys.readouterr().out
    assert calls == ["discover"]
    assert "Calculator" in output
    assert "Notepad" in output
