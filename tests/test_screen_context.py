from computer.screen_context import summarize_screen_context


def test_context_uses_only_available_named_enabled_controls():
    report = {
        "window": {"status": "ok", "window": "Editor", "controls": [
            {"name": "Save", "control_type": "Button", "enabled": True},
            {"name": "Cancel", "control_type": "Button", "enabled": False},
            {"name": "", "control_type": "Edit", "enabled": True},
        ]},
        "ocr": {"status": "ok"},
        "icons": {"status": "ok", "matches": [{"template": "save.png"}]},
    }
    result = summarize_screen_context(report)
    assert result["window_title"] == "Editor"
    assert result["control_types"] == {"Button": 2, "Edit": 1}
    assert [c["name"] for c in result["named_enabled_controls"]] == ["Save"]
    assert result["ocr_available"] is True
    assert result["icon_matches"] == 1


def test_context_handles_unavailable_layers():
    result = summarize_screen_context({"window": {"status": "error", "window": "stale"}})
    assert result["window_title"] is None
    assert result["control_types"] == {}
    assert result["named_enabled_controls"] == []
    assert result["icon_matches"] is None
    assert result["ocr_available"] is False


def test_context_limits_named_controls_and_preserves_truncation():
    controls = [{"name": str(i), "control_type": "Button", "enabled": True} for i in range(11)]
    result = summarize_screen_context({"window": {"status": "ok", "controls": controls}})
    assert len(result["named_enabled_controls"]) == 10
    assert result["controls_truncated"] is True
    result = summarize_screen_context({"window": {"status": "ok", "controls": [], "truncated": True}})
    assert result["controls_truncated"] is True
