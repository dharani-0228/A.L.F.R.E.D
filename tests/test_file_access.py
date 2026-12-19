import os

import pytest

from computer import file_access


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


def test_open_file_uses_windows_default_application(tmp_path, monkeypatch):
    target = tmp_path / "notes.txt"
    target.write_text("open me", encoding="utf-8")
    opened = []
    monkeypatch.setattr(file_access, "_is_on_allowed_drive", lambda _path: True)
    monkeypatch.setattr(file_access, "_is_sensitive_path", lambda _path: False)
    monkeypatch.setattr(file_access.os, "name", "nt")
    monkeypatch.setattr(file_access.os, "startfile", lambda path: opened.append(path), raising=False)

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
    monkeypatch.setattr(file_access.os, "name", "nt")
    monkeypatch.setattr(file_access.os, "startfile", lambda _path: pytest.fail("must not open"), raising=False)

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
    monkeypatch.setattr(file_access.os, "name", "nt")
    monkeypatch.setattr(file_access.os, "startfile", lambda _path: pytest.fail("must not open"), raising=False)

    with pytest.raises(file_access.FileAccessError):
        file_access.open_file(link)
