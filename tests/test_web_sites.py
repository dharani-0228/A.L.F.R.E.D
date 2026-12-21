from computer.web_sites import resolve_website

def test_named_sites():
    assert resolve_website("YouTube") == "https://www.youtube.com/"
    assert resolve_website("GitHub in web") == "https://github.com/"
    assert resolve_website("Gmail") == "https://mail.google.com/"

def test_explicit_domains():
    assert resolve_website("example.com") == "https://example.com/"
    assert resolve_website("notepad") is None
    assert resolve_website("chrome") is None
    assert resolve_website("javascript:alert(1)") is None
    assert resolve_website("example.com/path") is None
