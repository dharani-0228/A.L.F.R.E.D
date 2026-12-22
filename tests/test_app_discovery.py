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

def test_registered_app_unique_word_match():
    entries = [
        {"Name": "Lenovo Vantage", "AppID": "lenovo"},
        {"Name": "WhatsApp", "AppID": "whatsapp"},
        {"Name": "Visual Studio Code", "AppID": "vscode"},
    ]
    assert app_discovery.find_registered_app("vantage", entries) == "lenovo"
    assert app_discovery.find_registered_app("whatsapp", entries) == "whatsapp"
    assert app_discovery.find_registered_app("studio", entries) == "vscode"
    assert app_discovery.find_registered_app("app", entries) is None
    assert app_discovery.find_registered_app("unknown", entries) is None


def test_registered_app_ambiguous_names_do_not_launch():
    entries = [
        {"Name": "Example Editor", "AppID": "one"},
        {"Name": "Example Viewer", "AppID": "two"},
    ]
    assert app_discovery.find_registered_app("example", entries) is None
    assert app_discovery.find_registered_app("example editor", entries) == "one"
