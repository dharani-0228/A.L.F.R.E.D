import pytest

from computer import ui_inspection


class FakeRect:
    left = 10
    top = 20
    right = 110
    bottom = 60


class FakeInfo:
    def __init__(
        self, name="Save", control_type="Button", visible=True,
        enabled=True, is_password=False, automation_id="saveButton",
    ):
        self.name = name
        self.control_type = control_type
        self.visible = visible
        self.enabled = enabled
        self.is_password = is_password
        self.automation_id = automation_id
        self.class_name = "Button"
        self.process_id = 123
        self.rectangle = FakeRect()


class FakeControl:
    def __init__(self, info):
        self.element_info = info


class FakeWindow(FakeControl):
    def __init__(self, title, controls):
        super().__init__(FakeInfo(name=title, control_type="Window"))
        self._controls = controls

    def descendants(self):
        return self._controls


class FakeDesktop:
    """Mirrors pywinauto's real Desktop surface: windows(active_only=...).

    Desktop has no get_active() method in pywinauto itself (that lives on the
    element-info/wrapper classes), so this fake no longer offers one.
    """

    def __init__(self, windows, active=None):
        self._windows = windows
        self._active = active or (windows[0] if windows else None)

    def windows(self, active_only=False):
        if active_only:
            return [self._active] if self._active is not None else []
        return self._windows


def test_list_windows_returns_visible_window_metadata(monkeypatch):
    window = FakeWindow("Calculator", [])
    monkeypatch.setattr(ui_inspection, "_get_desktop", lambda: FakeDesktop([window]))
    assert ui_inspection.list_windows() == [{
        "title": "Calculator",
        "process_id": 123,
        "bounds": {"left": 10, "top": 20, "right": 110, "bottom": 60},
    }]


def test_inspect_window_returns_control_bounds(monkeypatch):
    button = FakeControl(FakeInfo(name="Save"))
    window = FakeWindow("Editor", [button])
    monkeypatch.setattr(ui_inspection, "_get_desktop", lambda: FakeDesktop([window]))

    result = ui_inspection.inspect_window("editor")
    assert result["window"] == "Editor"
    assert result["control_count"] == 1
    assert result["controls"][0]["name"] == "Save"
    assert result["controls"][0]["bounds"]["center_x"] == 60
    assert result["controls"][0]["bounds"]["center_y"] == 40


def test_inspect_window_redacts_edit_field_name(monkeypatch):
    edit = FakeControl(FakeInfo(name="sensitive typed text", control_type="Edit"))
    window = FakeWindow("Editor", [edit])
    monkeypatch.setattr(ui_inspection, "_get_desktop", lambda: FakeDesktop([window]))

    result = ui_inspection.inspect_window("Editor")
    assert result["controls"][0]["name"] == ""


def test_inspect_window_skips_password_controls(monkeypatch):
    password = FakeControl(FakeInfo(name="Password", control_type="Edit", is_password=True))
    button = FakeControl(FakeInfo(name="Continue"))
    window = FakeWindow("Login", [password, button])
    monkeypatch.setattr(ui_inspection, "_get_desktop", lambda: FakeDesktop([window]))

    result = ui_inspection.inspect_window("Login")
    assert [item["name"] for item in result["controls"]] == ["Continue"]


def test_inspect_window_skips_invisible_controls(monkeypatch):
    hidden = FakeControl(FakeInfo(name="Hidden", visible=False))
    window = FakeWindow("Editor", [hidden])
    monkeypatch.setattr(ui_inspection, "_get_desktop", lambda: FakeDesktop([window]))
    assert ui_inspection.inspect_window("Editor")["controls"] == []


def test_inspect_window_can_use_active_window(monkeypatch):
    window = FakeWindow("Active app", [])
    monkeypatch.setattr(ui_inspection, "_get_desktop", lambda: FakeDesktop([window]))
    assert ui_inspection.inspect_window()["window"] == "Active app"


def test_inspect_window_rejects_unknown_title(monkeypatch):
    window = FakeWindow("Editor", [])
    monkeypatch.setattr(ui_inspection, "_get_desktop", lambda: FakeDesktop([window]))
    with pytest.raises(ui_inspection.UIInspectionError):
        ui_inspection.inspect_window("Unknown")


@pytest.mark.parametrize("limit", [0, 501, True])
def test_inspect_window_rejects_invalid_control_limit(limit):
    with pytest.raises(ui_inspection.UIInspectionError):
        ui_inspection.inspect_window(max_controls=limit)


def test_list_windows_rejects_invalid_limit():
    with pytest.raises(ui_inspection.UIInspectionError):
        ui_inspection.list_windows(max_windows=0)


def test_inspect_window_hides_unnamed_container_noise_by_default(monkeypatch):
    unnamed_pane = FakeControl(FakeInfo(name="", control_type="Pane"))
    document = FakeControl(FakeInfo(name="Text editor", control_type="Document"))
    window = FakeWindow("Editor", [unnamed_pane, document])
    monkeypatch.setattr(ui_inspection, "_get_desktop", lambda: FakeDesktop([window]))
    result = ui_inspection.inspect_window("Editor")
    assert [item["name"] for item in result["controls"]] == ["Text editor"]


def test_inspect_window_can_include_unnamed_containers_for_debugging(monkeypatch):
    unnamed_pane = FakeControl(FakeInfo(name="", control_type="Pane"))
    window = FakeWindow("Editor", [unnamed_pane])
    monkeypatch.setattr(ui_inspection, "_get_desktop", lambda: FakeDesktop([window]))
    result = ui_inspection.inspect_window("Editor", include_unnamed=True)
    assert result["control_count"] == 1
    assert result["controls"][0]["control_type"] == "Pane"


def test_inspect_window_marks_truncated_only_when_more_controls_exist(monkeypatch):
    first = FakeControl(FakeInfo(name="One"))
    second = FakeControl(FakeInfo(name="Two"))
    window = FakeWindow("Editor", [first, second])
    monkeypatch.setattr(ui_inspection, "_get_desktop", lambda: FakeDesktop([window]))
    exact_limit = ui_inspection.inspect_window("Editor", max_controls=2)
    assert exact_limit["control_count"] == 2
    assert exact_limit["truncated"] is False
    window = FakeWindow("Editor", [first, second, FakeControl(FakeInfo(name="Three"))])
    monkeypatch.setattr(ui_inspection, "_get_desktop", lambda: FakeDesktop([window]))
    over_limit = ui_inspection.inspect_window("Editor", max_controls=2)
    assert over_limit["control_count"] == 2
    assert over_limit["truncated"] is True


def test_inspect_window_rejects_non_boolean_include_unnamed(monkeypatch):
    window = FakeWindow("Editor", [])
    monkeypatch.setattr(ui_inspection, "_get_desktop", lambda: FakeDesktop([window]))
    with pytest.raises(ui_inspection.UIInspectionError):
        ui_inspection.inspect_window("Editor", include_unnamed="yes")
