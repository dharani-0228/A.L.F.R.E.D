from computer import app_discovery as apps


def test_chrome_alias(tmp_path, monkeypatch):
    shortcut = tmp_path / "Google Chrome.lnk"
    shortcut.touch()
    monkeypatch.setattr(apps, "_start_menu_roots", lambda: [tmp_path])
    assert apps.find_application_shortcut("chrome") == shortcut
    assert apps.find_application_shortcut("Google Chrome") == shortcut
    assert apps.find_application_shortcut("missing") is None


def test_exact_name_preferred(tmp_path, monkeypatch):
    for name in ("Chrome", "Google Chrome"):
        (tmp_path / (name + ".lnk")).touch()
    monkeypatch.setattr(apps, "_start_menu_roots", lambda: [tmp_path])
    assert apps.find_application_shortcut("chrome").stem == "Chrome"
