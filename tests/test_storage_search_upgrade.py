from computer.item_discovery import find_items
from computer.file_access import search_files


def test_partial_file_and_folder_search(tmp_path):
    folder = tmp_path / "College Projects"
    folder.mkdir()
    file = folder / "Physics Notes.pdf"
    file.write_text("sample", encoding="utf-8")
    assert find_items("projects", kind="folder", roots=[tmp_path], partial=True) == [folder]
    assert find_items("notes", kind="file", roots=[tmp_path], partial=True) == [file]
    assert search_files("notes", roots=[tmp_path]) == [str(file)]


def test_exact_search_does_not_match_substrings(tmp_path):
    (tmp_path / "Report 2026.txt").write_text("sample", encoding="utf-8")
    assert find_items("report", kind="file", roots=[tmp_path]) == []
