from pathlib import Path

from interface.orb_workspace import (
    format_percent,
    format_uptime,
    normalize_orb_state,
)


def test_orb_state_accepts_only_the_four_reference_states():
    assert [normalize_orb_state(value) for value in (
        "idle", "thinking", "responding", "alert"
    )] == ["idle", "thinking", "responding", "alert"]
    assert normalize_orb_state("listening") == "idle"
    assert normalize_orb_state(None) == "idle"


def test_uptime_format_is_stable():
    assert format_uptime(0) == "00:00:00"
    assert format_uptime(3661) == "01:01:01"
    assert format_uptime(90061) == "1d 01:01"


def test_percent_format_handles_missing_and_out_of_range_values():
    assert format_percent(42.4) == "42%"
    assert format_percent(None) == "--"
    assert format_percent("unknown") == "--"
    assert format_percent(125) == "100%"
    assert format_percent(-1) == "0%"


def test_windows_gui_entry_points_launch_the_orb_workspace():
    project_root = Path(__file__).resolve().parents[1]
    gui = (project_root / "run_gui.py").read_text(encoding="utf-8")
    web_gui = (project_root / "run_web_gui.py").read_text(encoding="utf-8")

    assert "from interface.orb_workspace import launch" in gui
    assert "from interface.orb_workspace import launch as launch_native" in web_gui
