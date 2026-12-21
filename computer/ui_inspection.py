"""Local Windows UI Automation inspection for ALFRED.

Reads visible UI control metadata through Microsoft's UI Automation interfaces.
It does not click controls, type text, or read text-field contents.
"""

from __future__ import annotations


class UIInspectionError(Exception):
    """Raised when Windows UI inspection is unavailable or invalid."""


def _get_desktop():
    """Load pywinauto only when Windows UI inspection is requested."""
    try:
        from pywinauto import Desktop
    except ImportError as error:
        raise UIInspectionError(
            "Windows UI inspection is not installed. Run: "
            "python -m pip install -r requirements-desktop.txt"
        ) from error
    try:
        return Desktop(backend="uia")
    except Exception as error:
        raise UIInspectionError(f"Could not connect to Windows UI Automation: {error}") from error


def _safe_property(obj, name, default=None):
    try:
        value = getattr(obj, name)
        return value if value is not None else default
    except Exception:
        return default


def _window_title(window) -> str:
    info = window.element_info
    return str(_safe_property(info, "name", "") or "").strip()


def list_windows(max_windows: int = 50) -> list[dict]:
    """List visible top-level windows without inspecting their contents."""
    if isinstance(max_windows, bool) or not isinstance(max_windows, int) or not 1 <= max_windows <= 100:
        raise UIInspectionError("max_windows must be a whole number from 1 to 100.")

    try:
        windows = _get_desktop().windows()
    except UIInspectionError:
        raise
    except Exception as error:
        raise UIInspectionError(f"Could not list open windows: {error}") from error

    results = []
    for window in windows:
        info = window.element_info
        if _safe_property(info, "visible", True) is False:
            continue
        title = _window_title(window)
        if not title:
            continue
        rect = _safe_property(info, "rectangle")
        bounds = None
        if rect is not None:
            bounds = {
                "left": int(_safe_property(rect, "left", 0)),
                "top": int(_safe_property(rect, "top", 0)),
                "right": int(_safe_property(rect, "right", 0)),
                "bottom": int(_safe_property(rect, "bottom", 0)),
            }
        results.append({
            "title": title,
            "process_id": _safe_property(info, "process_id"),
            "bounds": bounds,
        })
        if len(results) >= max_windows:
            break
    return results


def _describe_control(control, window_title: str) -> dict | None:
    info = control.element_info
    if _safe_property(info, "visible", True) is False:
        return None

    control_type = str(_safe_property(info, "control_type", "Unknown") or "Unknown")
    # Do not expose values or accessible names of editable fields. Password
    # controls are excluded entirely as an additional privacy safeguard.
    if _safe_property(info, "is_password", False) is True:
        return None
    name = "" if control_type.casefold() == "edit" else str(
        _safe_property(info, "name", "") or ""
    ).strip()

    rect = _safe_property(info, "rectangle")
    if rect is None:
        bounds = None
    else:
        bounds = {
            "left": int(_safe_property(rect, "left", 0)),
            "top": int(_safe_property(rect, "top", 0)),
            "right": int(_safe_property(rect, "right", 0)),
            "bottom": int(_safe_property(rect, "bottom", 0)),
        }
        bounds["width"] = max(0, bounds["right"] - bounds["left"])
        bounds["height"] = max(0, bounds["bottom"] - bounds["top"])
        bounds["center_x"] = bounds["left"] + bounds["width"] // 2
        bounds["center_y"] = bounds["top"] + bounds["height"] // 2

    return {
        "window": window_title,
        "name": name,
        "control_type": control_type,
        "automation_id": str(_safe_property(info, "automation_id", "") or ""),
        "class_name": str(_safe_property(info, "class_name", "") or ""),
        "enabled": bool(_safe_property(info, "enabled", False)),
        "visible": True,
        "bounds": bounds,
    }


def inspect_window(title: str | None = None, max_controls: int = 150) -> dict:
    """Inspect visible UI control metadata in a titled or currently active window.

    Editable-field contents are never read. The result is metadata only and
    must not be treated as proof that a control is safe to activate.
    """
    if isinstance(max_controls, bool) or not isinstance(max_controls, int) or not 1 <= max_controls <= 500:
        raise UIInspectionError("max_controls must be a whole number from 1 to 500.")
    if title is not None and (not isinstance(title, str) or not title.strip()):
        raise UIInspectionError("Window title must be a non-empty string.")

    desktop = _get_desktop()
    try:
        if title is None:
            # Desktop has no get_active(); that method only exists on the
            # lower-level element-info/wrapper classes. windows(active_only=True)
            # is pywinauto's documented way to find the active top-level window.
            active_windows = desktop.windows(active_only=True)
            window = active_windows[0] if active_windows else None
            if window is None:
                raise UIInspectionError("No active window was found.")
        else:
            candidates = desktop.windows()
            query = title.strip().casefold()
            exact = [item for item in candidates if _window_title(item).casefold() == query]
            matches = exact or [item for item in candidates if query in _window_title(item).casefold()]
            if not matches:
                raise UIInspectionError(f"No open window matched: {title.strip()}")
            if len(matches) > 1:
                titles = ", ".join(_window_title(item) for item in matches)
                raise UIInspectionError(f"Multiple windows matched: {titles}. Use a more specific title.")
            window = matches[0]

        actual_title = _window_title(window) or "Untitled window"
        controls = []
        try:
            descendants = window.descendants()
        except Exception as error:
            raise UIInspectionError(f"Could not inspect window controls: {error}") from error

        for control in descendants:
            try:
                item = _describe_control(control, actual_title)
            except Exception:
                # A single inaccessible UI element should not stop inspection.
                continue
            if item is not None:
                controls.append(item)
            if len(controls) >= max_controls:
                break

        return {
            "window": actual_title,
            "control_count": len(controls),
            "truncated": len(controls) >= max_controls,
            "controls": controls,
        }
    except UIInspectionError:
        raise
    except Exception as error:
        raise UIInspectionError(f"Windows UI inspection failed: {error}") from error
