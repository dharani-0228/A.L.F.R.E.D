import os

from computer import app_discovery


def test_discover_applications_lists_start_menu_shortcuts(tmp_path, monkeypatch):
    programs = (
        tmp_path
        / "user"
        / "Microsoft"
        / "Windows"
        / "Start Menu"
        / "Programs"
    )
    nested = programs / "Utilities"
    nested.mkdir(parents=True)

    (programs / "Example App.lnk").write_text("", encoding="utf-8")
    (nested / "Another App.lnk").write_text("", encoding="utf-8")
    (programs / "not-an-app.txt").write_text("", encoding="utf-8")

    monkeypatch.setenv("APPDATA", str(tmp_path / "user"))
    monkeypatch.delenv("PROGRAMDATA", raising=False)

    assert app_discovery.discover_applications() == [
        "Another App",
        "Example App",
    ]


def test_find_application_shortcut_is_case_insensitive(tmp_path, monkeypatch):
    programs = (
        tmp_path
        / "user"
        / "Microsoft"
        / "Windows"
        / "Start Menu"
        / "Programs"
    )
    programs.mkdir(parents=True)
    shortcut = programs / "Example App.lnk"
    shortcut.write_text("", encoding="utf-8")

    monkeypatch.setenv("APPDATA", str(tmp_path / "user"))
    monkeypatch.delenv("PROGRAMDATA", raising=False)

    assert app_discovery.find_application_shortcut("  example app ") == shortcut


def test_open_discovered_application_uses_windows_shortcut(
    tmp_path, monkeypatch
):
    programs = (
        tmp_path
        / "user"
        / "Microsoft"
        / "Windows"
        / "Start Menu"
        / "Programs"
    )
    programs.mkdir(parents=True)
    shortcut = programs / "Example App.lnk"
    shortcut.write_text("", encoding="utf-8")

    monkeypatch.setenv("APPDATA", str(tmp_path / "user"))
    monkeypatch.delenv("PROGRAMDATA", raising=False)

    opened_paths = []
    monkeypatch.setattr(os, "startfile", opened_paths.append, raising=False)

    result = app_discovery.open_discovered_application("Example App")

    assert result == "Opening Example App."
    assert opened_paths == [str(shortcut)]


def test_unknown_application_is_not_launched(monkeypatch):
    monkeypatch.setattr(
        app_discovery,
        "find_application_shortcut",
        lambda _name: None,
    )

    result = app_discovery.open_discovered_application("Unknown App")

    assert "Could not find" in result


def test_discover_all_applications_combines_shortcuts_and_registered_apps(monkeypatch):
    monkeypatch.setattr(
        app_discovery, "discover_applications",
        lambda: ["Notepad", "Visual Studio Code"],
    )
    monkeypatch.setattr(
        app_discovery, "discover_registered_apps",
        lambda: [
            {"Name": "Notepad", "AppID": "notepad"},
            {"Name": "Calculator", "AppID": "calculator"},
        ],
    )

    assert app_discovery.discover_all_applications() == [
        "Calculator", "Notepad", "Visual Studio Code"
    ]
