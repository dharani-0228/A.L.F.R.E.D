import main as main_module


def run_commands(monkeypatch, commands):
    iterator = iter(commands)
    monkeypatch.setattr("builtins.input", lambda _prompt: next(iterator))


def test_list_windows_command_prints_window_titles(monkeypatch, capsys):
    run_commands(monkeypatch, ["list windows", "exit"])
    monkeypatch.setattr(
        "computer.ui_inspection.list_windows",
        lambda: [
            {"title": "Calculator", "bounds": {"left": 10, "top": 20, "right": 210, "bottom": 120}},
            {"title": "Editor", "bounds": None},
        ],
    )
    main_module.main()
    output = capsys.readouterr().out
    assert "Calculator" in output
    assert "Editor" in output
    assert "200x100" in output


def test_inspect_active_window_command_prints_control_metadata(monkeypatch, capsys):
    run_commands(monkeypatch, ["inspect active window", "exit"])
    calls = []
    monkeypatch.setattr(
        "computer.ui_inspection.inspect_window",
        lambda title=None: calls.append(title) or {
            "window": "Editor",
            "control_count": 1,
            "truncated": False,
            "controls": [{
                "name": "Save",
                "control_type": "Button",
                "enabled": True,
                "bounds": {"center_x": 40, "center_y": 50},
            }],
        },
    )
    main_module.main()
    output = capsys.readouterr().out
    assert calls == [None]
    assert "Button: Save" in output
    assert "(40, 50)" in output


def test_inspect_window_command_passes_exact_title(monkeypatch, capsys):
    run_commands(monkeypatch, ['inspect window "Calculator"', "exit"])
    calls = []
    monkeypatch.setattr(
        "computer.ui_inspection.inspect_window",
        lambda title=None: calls.append(title) or {
            "window": "Calculator",
            "control_count": 0,
            "truncated": False,
            "controls": [],
        },
    )
    main_module.main()
    assert calls == ["Calculator"]
    assert "Calculator exposes 0 visible control(s)" in capsys.readouterr().out


def test_inspect_window_command_requires_title(monkeypatch, capsys):
    run_commands(monkeypatch, ["inspect window", "exit"])
    main_module.main()
    assert "Tell me the exact window title" in capsys.readouterr().out
