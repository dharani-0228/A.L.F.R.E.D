from computer import launch_targets as targets
from computer import app_discovery as apps

def test_registered_app_exact():
    entries = [{"Name": "Lenovo Vantage", "AppID": "vendor!app"}]
    assert apps.find_registered_app("lenovo vantage", entries) == "vendor!app"
    assert apps.find_registered_app("unknown", entries) is None

def test_app_before_web(monkeypatch):
    monkeypatch.setattr(targets, "find_application_shortcut", lambda name: None)
    monkeypatch.setattr(targets, "open_registered_application", lambda name: "Opening WhatsApp.")
    assert targets.open_target("whatsapp") == "Opening WhatsApp."

def test_explicit_web(monkeypatch):
    monkeypatch.setattr(targets.webbrowser, "open", lambda url, new: url == "https://web.whatsapp.com/")
    assert "browser" in targets.open_target("whatsapp in web")

def test_no_silent_web_fallback(monkeypatch):
    monkeypatch.setattr(targets, "find_application_shortcut", lambda name: None)
    monkeypatch.setattr(targets, "open_registered_application", lambda name: None)
    assert "No installed app" in targets.open_target("whatsapp")

def test_picture_folder(monkeypatch):
    monkeypatch.setattr(targets, "open_known_folder", lambda name: "Opening picture folder." if name == "picture folder" else None)
    assert targets.open_target("picture folder") == "Opening picture folder."



def test_explicit_named_folder_search(monkeypatch, tmp_path):
    folder = tmp_path / "ALFRED"
    monkeypatch.setattr(targets, "open_known_folder", lambda name: None)
    monkeypatch.setattr(targets, "find_items", lambda name, kind=None: [folder])
    monkeypatch.setattr(targets, "open_item", lambda path: f"Opening {path}.")
    assert targets.open_target("folder ALFRED") == f"Opening {folder}."


def test_plain_unknown_name_uses_fast_search(monkeypatch):
    monkeypatch.setattr(targets, "open_known_folder", lambda name: None)
    monkeypatch.setattr(targets, "find_application_shortcut", lambda name: None)
    monkeypatch.setattr(targets, "open_registered_application", lambda name: None)

    def fake_find(name, **kwargs):
        assert kwargs.get("include_drives") is False
        return []

    monkeypatch.setattr(targets, "find_items", fake_find)
    assert "Could not find an app or folder" in targets.open_target("unknown application")


def test_folder_command_variants():
    from computer.item_discovery import parse_item_request
    assert parse_item_request("folder Certificates") == ("folder", "Certificates")
    assert parse_item_request("Certificates folder") == ("folder", "Certificates")
