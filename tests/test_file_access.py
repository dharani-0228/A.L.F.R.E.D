import os

import pytest

from computer import file_access


class _FakeWindowsOS:
    """Stands in for the os module inside file_access during a test.

    file_access.open_file() checks os.name == "nt" right before calling
    os.startfile(). Monkeypatching the *real* os.name (the usual way to
    simulate "we're on Windows") also changes what pathlib.Path() builds:
    on Python 3.12+, Path(existing_path) re-picks WindowsPath vs PosixPath
    from the live os.name, so a path created before the patch silently
    becomes a WindowsPath that can't see the real file on this (POSIX) test
    machine, and exists()/is_file() wrongly return False.

    This fake replaces only file_access's own `os` name binding, so pathlib
    (which reads the real, untouched os module) keeps working normally,
    while code inside file_access.py that reads os.name/os.startfile still
    sees what the test wants.
    """

    name = "nt"

    def __init__(self, startfile):
        self.startfile = startfile

    def __getattr__(self, attribute):
        return getattr(os, attribute)


def test_search_files_finds_matching_name(tmp_path):
    target = tmp_path / "college_notes.txt"
    target.write_text("hello", encoding="utf-8")

    results = file_access.search_files("college", roots=[tmp_path])

    assert results == [str(target)]


def test_search_files_skips_hidden_and_sensitive_entries(tmp_path):
    hidden = tmp_path / ".private"
    hidden.mkdir()
    (hidden / "notes.txt").write_text("hidden", encoding="utf-8")
    (tmp_path / "password_backup.txt").write_text("secret", encoding="utf-8")

    results = file_access.search_files("notes", roots=[tmp_path])
    sensitive_results = file_access.search_files("password", roots=[tmp_path])

    assert results == []
    assert sensitive_results == []


def test_search_files_rejects_empty_query(tmp_path):
    with pytest.raises(file_access.FileAccessError):
        file_access.search_files("  ", roots=[tmp_path])


@pytest.mark.parametrize("invalid_limit", [0, -1, True, 1.5, "10"])
def test_search_files_rejects_invalid_result_limits(tmp_path, invalid_limit):
    with pytest.raises(file_access.FileAccessError):
        file_access.search_files("notes", roots=[tmp_path], max_results=invalid_limit)


def test_read_text_file_reads_supported_text(tmp_path, monkeypatch):
    target = tmp_path / "notes.txt"
    target.write_text("ALFRED file access test", encoding="utf-8")
    monkeypatch.setattr(file_access, "_is_on_allowed_drive", lambda _path: True)
    monkeypatch.setattr(file_access, "_is_sensitive_path", lambda _path: False)

    assert file_access.read_text_file(target) == "ALFRED file access test"


def test_read_text_file_blocks_sensitive_names(tmp_path, monkeypatch):
    target = tmp_path / ".env"
    target.write_text("API_KEY=do-not-read", encoding="utf-8")
    monkeypatch.setattr(file_access, "_is_on_allowed_drive", lambda _path: True)

    with pytest.raises(file_access.FileAccessError):
        file_access.read_text_file(target)


def test_read_text_file_blocks_unsupported_extensions(tmp_path, monkeypatch):
    target = tmp_path / "archive.exe"
    target.write_bytes(b"not text")
    monkeypatch.setattr(file_access, "_is_on_allowed_drive", lambda _path: True)
    monkeypatch.setattr(file_access, "_is_sensitive_path", lambda _path: False)

    with pytest.raises(file_access.FileAccessError):
        file_access.read_text_file(target)


def test_open_file_reports_default_application_errors(tmp_path, monkeypatch):
    target = tmp_path / "notes.txt"
    target.write_text("open me", encoding="utf-8")
    monkeypatch.setattr(file_access, "_is_on_allowed_drive", lambda _path: True)
    monkeypatch.setattr(file_access, "_is_sensitive_path", lambda _path: False)

    def fail_to_open(_path):
        raise OSError("No application is associated with this file type")

    monkeypatch.setattr(file_access, "os", _FakeWindowsOS(startfile=fail_to_open))

    with pytest.raises(file_access.FileAccessError, match="could not open"):
        file_access.open_file(target)


def test_open_file_uses_windows_default_application(tmp_path, monkeypatch):
    target = tmp_path / "notes.txt"
    target.write_text("open me", encoding="utf-8")
    opened = []
    monkeypatch.setattr(file_access, "_is_on_allowed_drive", lambda _path: True)
    monkeypatch.setattr(file_access, "_is_sensitive_path", lambda _path: False)
    monkeypatch.setattr(
        file_access, "os", _FakeWindowsOS(startfile=lambda path: opened.append(path))
    )

    result = file_access.open_file(target)

    assert opened == [str(target)]
    assert result.startswith("Opening ")

def test_read_text_file_blocks_symlink_to_sensitive_target(tmp_path, monkeypatch):
    protected = tmp_path / ".private"
    protected.mkdir()
    secret = protected / "notes.txt"
    secret.write_text("do-not-read", encoding="utf-8")
    link = tmp_path / "ordinary_notes.txt"

    try:
        link.symlink_to(secret)
    except (OSError, NotImplementedError):
        pytest.skip("This Windows environment does not permit creating symlinks.")

    monkeypatch.setattr(file_access, "_is_on_allowed_drive", lambda _path: True)

    with pytest.raises(file_access.FileAccessError):
        file_access.read_text_file(link)



def test_open_file_blocks_sensitive_names(tmp_path, monkeypatch):
    target = tmp_path / ".env"
    target.write_text("API_KEY=do-not-open", encoding="utf-8")
    monkeypatch.setattr(file_access, "_is_on_allowed_drive", lambda _path: True)
    monkeypatch.setattr(
        file_access,
        "os",
        _FakeWindowsOS(startfile=lambda _path: pytest.fail("must not open")),
    )

    with pytest.raises(file_access.FileAccessError):
        file_access.open_file(target)


def test_open_file_blocks_symlink_to_protected_target(tmp_path, monkeypatch):
    protected = tmp_path / ".private"
    protected.mkdir()
    secret = protected / "notes.txt"
    secret.write_text("do-not-open", encoding="utf-8")
    link = tmp_path / "ordinary_notes.txt"
    try:
        link.symlink_to(secret)
    except (OSError, NotImplementedError):
        pytest.skip("This Windows environment does not permit creating symlinks.")

    monkeypatch.setattr(file_access, "_is_on_allowed_drive", lambda _path: True)
    monkeypatch.setattr(
        file_access,
        "os",
        _FakeWindowsOS(startfile=lambda _path: pytest.fail("must not open")),
    )

    with pytest.raises(file_access.FileAccessError):
        file_access.open_file(link)



def test_allowed_drive_policy_accepts_only_fixed_c_and_d(monkeypatch):
    class FakePath:
        def __init__(self, value):
            self.drive = str(value)[:2].upper()

        def resolve(self, strict=False):
            return self

    class FakeOS:
        name = "nt"

    monkeypatch.setattr(file_access, "Path", FakePath)
    monkeypatch.setattr(file_access, "os", FakeOS())
    monkeypatch.setattr(
        file_access,
        "_is_fixed_local_drive",
        lambda drive: drive in {"C:", "D:"},
    )

    assert file_access._is_on_allowed_drive("C:\\notes.txt") is True
    assert file_access._is_on_allowed_drive("D:\\notes.txt") is True
    assert file_access._is_on_allowed_drive("E:\\notes.txt") is False


def test_allowed_drive_policy_rejects_removable_or_mapped_d_drive(monkeypatch):
    class FakePath:
        def __init__(self, value):
            self.drive = str(value)[:2].upper()

        def resolve(self, strict=False):
            return self

    class FakeOS:
        name = "nt"

    monkeypatch.setattr(file_access, "Path", FakePath)
    monkeypatch.setattr(file_access, "os", FakeOS())
    monkeypatch.setattr(
        file_access,
        "_is_fixed_local_drive",
        lambda drive: drive == "C:",
    )

    assert file_access._is_on_allowed_drive("C:\\notes.txt") is True
    assert file_access._is_on_allowed_drive("D:\\notes.txt") is False



def test_search_roots_only_checks_fixed_c_and_d_volumes(monkeypatch):
    class FakePath:
        def __init__(self, value):
            self.value = str(value)

        def is_dir(self):
            return True

        def __str__(self):
            return self.value

        def __eq__(self, other):
            return isinstance(other, FakePath) and self.value == other.value

    class FakeWindowsOS:
        name = "nt"

    probed = []
    monkeypatch.setattr(file_access, "Path", FakePath)
    monkeypatch.setattr(file_access, "os", FakeWindowsOS())
    monkeypatch.setattr(
        file_access,
        "_is_fixed_local_drive",
        lambda drive: probed.append(drive) or True,
    )

    roots = file_access.get_search_roots()

    assert [str(root) for root in roots] == ["C:\\", "D:\\"]
    assert probed == ["C:", "D:"]
