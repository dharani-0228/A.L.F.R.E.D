from computer import close_targets


class FakeWindow:
    def __init__(self, title, pid=10):
        self.title = title
        self.pid = pid
        self.closed = False
        self.keys = []

    def window_text(self):
        return self.title

    def is_visible(self):
        return True

    def process_id(self):
        return self.pid

    def close(self):
        self.closed = True

    def type_keys(self, keys, set_foreground=True):
        self.keys.append((keys, set_foreground))


class FakeDesktop:
    def __init__(self, windows):
        self._windows = windows

    def windows(self):
        return self._windows


def test_close_target_closes_one_matching_app_window(monkeypatch):
    window = FakeWindow("Calculator")
    monkeypatch.setattr(close_targets, "_desktop", lambda: FakeDesktop([window]))

    result = close_targets.close_target("calculator")

    assert "close" in result.lower()
    assert window.closed is True


def test_close_target_reports_ambiguous_windows_without_closing(monkeypatch):
    first = FakeWindow("Report - Notepad", pid=10)
    second = FakeWindow("Notes - Notepad", pid=11)
    monkeypatch.setattr(
        close_targets, "_desktop", lambda: FakeDesktop([first, second])
    )

    result = close_targets.close_target("notepad")

    assert "more than one" in result.lower()
    assert first.closed is False
    assert second.closed is False


def test_close_target_closes_matching_browser_tab_not_whole_window(monkeypatch):
    window = FakeWindow("YouTube - Google Chrome")
    monkeypatch.setattr(close_targets, "_desktop", lambda: FakeDesktop([window]))

    result = close_targets.close_target("youtube")

    assert "tab" in result.lower()
    assert window.closed is False
    assert window.keys == [("^w", True)]


def test_close_target_does_not_close_unmatched_window(monkeypatch):
    window = FakeWindow("Calculator")
    monkeypatch.setattr(close_targets, "_desktop", lambda: FakeDesktop([window]))

    result = close_targets.close_target("notepad")

    assert "couldn't find" in result.lower()
    assert window.closed is False



def test_close_target_accepts_natural_folder_phrases(monkeypatch):
    window = FakeWindow("Downloads")
    monkeypatch.setattr(close_targets, "_desktop", lambda: FakeDesktop([window]))

    result = close_targets.close_target("the Downloads folder")

    assert "close" in result.lower()
    assert window.closed is True



def test_close_target_matches_document_by_full_windows_path(monkeypatch):
    window = FakeWindow("project-notes.txt - Notepad")
    monkeypatch.setattr(close_targets, "_desktop", lambda: FakeDesktop([window]))

    result = close_targets.close_target(r"C:\\Users\\Student\\Documents\\project-notes.txt")

    assert "close" in result.lower()
    assert window.closed is True
