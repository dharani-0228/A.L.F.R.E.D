from computer.item_discovery import find_items, parse_item_request


def test_parse_requests():
    assert parse_item_request("folder ALFRED") == ("folder", "ALFRED")
    assert parse_item_request("ALFRED folder") == ("folder", "ALFRED")
    assert parse_item_request("file report.txt") == ("file", "report.txt")
    assert parse_item_request("report.txt file") == ("file", "report.txt")


def test_find_named_items(tmp_path):
    folder = tmp_path / "ALFRED"
    folder.mkdir()
    (folder / "Report.txt").write_text("test", encoding="utf-8")
    assert find_items("alfred", "folder", roots=[tmp_path]) == [folder]
    assert find_items("REPORT", "file", roots=[tmp_path]) == [folder / "Report.txt"]
    assert find_items("missing", roots=[tmp_path]) == []


def test_duplicate_names(tmp_path):
    for name in ("one", "two"):
        (tmp_path / name / "same").mkdir(parents=True)
    assert len(find_items("same", "folder", roots=[tmp_path])) == 2
