import os
from pathlib import Path

import pytest

from computer import device_index
from computer.device_index import DeviceIndex


def test_scan_indexes_files_folders_and_basic_metadata(tmp_path, monkeypatch):
    project = tmp_path / "College" / "Python"
    project.mkdir(parents=True)
    script = project / "main.py"
    script.write_text("print('hello')", encoding="utf-8")
    notes = tmp_path / "notes.txt"
    notes.write_text("notes", encoding="utf-8")
    monkeypatch.setattr(DeviceIndex, "_discover_app_records", staticmethod(lambda: []))

    index = DeviceIndex(tmp_path / "index.db")
    summary = index.scan([tmp_path])

    assert summary.status == "complete"
    assert summary.files == 2
    assert summary.folders >= 3
    found = index.search_items("main.py", kind="file")
    assert len(found) == 1
    assert found[0]["path"] == os.path.normcase(str(script.resolve()))
    assert found[0]["size_bytes"] == script.stat().st_size
    assert found[0]["extension"] == ".py"


def test_same_name_files_are_disambiguated_by_full_path_and_metadata(tmp_path, monkeypatch):
    first = tmp_path / "College" / "report.pdf"
    second = tmp_path / "Downloads" / "report.pdf"
    first.parent.mkdir()
    second.parent.mkdir()
    first.write_bytes(b"first")
    second.write_bytes(b"a longer second copy")
    monkeypatch.setattr(DeviceIndex, "_discover_app_records", staticmethod(lambda: []))

    index = DeviceIndex(tmp_path / "index.db")
    index.scan([tmp_path])
    matches = index.find_same_name("report.pdf", kind="file")

    assert len(matches) == 2
    assert {Path(item["path"]).parent.name for item in matches} == {"College", "Downloads"}
    assert {item["size_bytes"] for item in matches} == {5, len(b"a longer second copy")}
    assert len(index.list_duplicate_name_groups()) == 1


def test_scan_skips_hidden_and_sensitive_names(tmp_path, monkeypatch):
    hidden = tmp_path / ".private"
    hidden.mkdir()
    (hidden / "hidden.txt").write_text("hidden", encoding="utf-8")
    (tmp_path / "password_backup.txt").write_text("sensitive", encoding="utf-8")
    (tmp_path / "visible.txt").write_text("visible", encoding="utf-8")
    monkeypatch.setattr(DeviceIndex, "_discover_app_records", staticmethod(lambda: []))

    index = DeviceIndex(tmp_path / "index.db")
    index.scan([tmp_path])

    assert len(index.find_same_name("visible.txt")) == 1
    assert index.find_same_name("hidden.txt") == []
    assert index.find_same_name("password_backup.txt") == []


def test_complete_rescan_removes_deleted_paths(tmp_path, monkeypatch):
    target = tmp_path / "temporary.txt"
    target.write_text("temporary", encoding="utf-8")
    monkeypatch.setattr(DeviceIndex, "_discover_app_records", staticmethod(lambda: []))
    index = DeviceIndex(tmp_path / "index.db")
    index.scan([tmp_path])
    target.unlink()

    summary = index.scan([tmp_path])

    assert summary.stale_entries_removed >= 1
    assert index.find_same_name("temporary.txt") == []


def test_partial_scan_keeps_old_entries_when_a_folder_cannot_be_read(tmp_path, monkeypatch):
    target = tmp_path / "keep-old-record.txt"
    target.write_text("existing", encoding="utf-8")
    monkeypatch.setattr(DeviceIndex, "_discover_app_records", staticmethod(lambda: []))
    index = DeviceIndex(tmp_path / "index.db")
    index.scan([tmp_path])
    original_walk = os.walk

    def partially_failing_walk(root, *, topdown, followlinks, onerror):
        yield str(root), [], []
        onerror(PermissionError("access denied"))

    monkeypatch.setattr(device_index.os, "walk", partially_failing_walk)
    summary = index.scan([tmp_path])
    monkeypatch.setattr(device_index.os, "walk", original_walk)

    assert summary.status == "partial"
    assert summary.errors == 1
    assert index.find_same_name("keep-old-record.txt")


def test_application_index_preserves_distinct_sources(tmp_path, monkeypatch):
    monkeypatch.setattr(
        DeviceIndex,
        "_discover_app_records",
        staticmethod(lambda: [
            {"name": "Visual Studio Code", "source": "start_menu", "target": "C:/Start/Code.lnk", "app_id": None, "shortcut_path": "C:/Start/Code.lnk"},
            {"name": "Visual Studio Code", "source": "windows_registered", "target": "Microsoft.VisualStudioCode", "app_id": "Microsoft.VisualStudioCode", "shortcut_path": None},
        ]),
    )
    index = DeviceIndex(tmp_path / "index.db")

    summary = index.scan([tmp_path])
    matches = index.search_applications("visual studio")

    assert summary.applications == 2
    assert len(matches) == 2
    assert {entry["source"] for entry in matches} == {"start_menu", "windows_registered"}


def test_search_handles_empty_queries_and_rejects_invalid_limits(tmp_path):
    index = DeviceIndex(tmp_path / "index.db")
    assert index.search_items("  ") == []
    assert index.find_same_name("") == []
    with pytest.raises(ValueError):
        index.search_items("report", limit=0)
