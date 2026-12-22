import pytest
from computer.screen_targets import identify_targets


def test_rank_and_type_filter():
    report = {"window": {"status": "ok", "controls": [
        {"name": "Save as", "control_type": "Button", "enabled": True},
        {"name": "Save", "control_type": "Button", "enabled": True},
        {"name": "Save", "control_type": "Button", "enabled": False},
    ]}}
    result = identify_targets(report, "save", control_type="Button")
    assert [c["score"] for c in result["candidates"]] == [100, 75]
    assert not result["ambiguous"]


def test_ambiguity_and_ocr_dedup():
    report = {"window": {"status": "ok", "controls": [
        {"name": "Save", "control_type": "Button", "enabled": True,
         "bounds": {"center_x": 10, "center_y": 20}},
        {"name": "Save", "control_type": "Button", "enabled": True,
         "bounds": {"center_x": 30, "center_y": 20}},
    ]}, "ocr": {"status": "ok", "lines": [
        {"text": "Save", "center_x": 10, "center_y": 20}]}}
    result = identify_targets(report, "SAVE")
    assert result["ambiguous"]
    assert len(result["candidates"]) == 2
    assert result["read_only"]


def test_ocr_and_missing_layers():
    report = {"ocr": {"status": "ok", "lines": [{"text": "Search"}]}}
    assert identify_targets(report, "search")["candidates"][0]["source"] == "ocr"
    assert not identify_targets(report, "search", control_type="Edit")["candidates"]
    assert not identify_targets({}, "search")["candidates"]


@pytest.mark.parametrize("query", ["", "  ", None])
def test_invalid_query(query):
    with pytest.raises(ValueError):
        identify_targets({}, query)


def test_limit_and_truncation():
    with pytest.raises(ValueError):
        identify_targets({}, "save", limit=0)
    result = identify_targets({"window": {"status": "ok", "truncated": True}}, "save")
    assert result["truncated"]
