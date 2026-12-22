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
        raise UIInspectionError(
            f"Could not connect to Windows UI Automation: {error}"
        ) from error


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
    if (
        isinstance(max_windows, bool)
        or not isinstance(max_windows, int)
        or not 1 <= max_windows <= 100
    ):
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


def _describe_control(
    control,
    window_title: str,
    *,
    include_unnamed: bool = False,
) -> dict | None:
    info = control.element_info
    if _safe_property(info, "visible", True) is False:
        return None

    control_type = str(
        _safe_property(info, "control_type", "Unknown") or "Unknown"
    )
    if _safe_property(info, "is_password", False) is True:
        return None

    name = "" if control_type.casefold() == "edit" else str(
        _safe_property(info, "name", "") or ""
    ).strip()

    # Unnamed container nodes add little meaning and often dominate UIA output.
    # Keep named containers and unnamed actionable/content controls.
    if (
        not include_unnamed
        and not name
        and control_type.casefold() in {"pane", "group", "custom"}
    ):
        return None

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


def inspect_window(
    title: str | None = None,
    max_controls: int = 150,
    *,
    include_unnamed: bool = False,
) -> dict:
    """Inspect visible control metadata in an active or titled window.

    Editable-field contents are never read. Password controls are excluded.
    Unnamed container nodes are hidden by default to reduce noise; set
    include_unnamed=True when diagnosing an accessibility tree.
    """
    if (
        isinstance(max_controls, bool)
        or not isinstance(max_controls, int)
        or not 1 <= max_controls <= 500
    ):
        raise UIInspectionError("max_controls must be a whole number from 1 to 500.")
    if title is not None and (not isinstance(title, str) or not title.strip()):
        raise UIInspectionError("Window title must be a non-empty string.")
    if not isinstance(include_unnamed, bool):
        raise UIInspectionError("include_unnamed must be True or False.")

    desktop = _get_desktop()
    try:
        if title is None:
            active_windows = desktop.windows(active_only=True)
            window = active_windows[0] if active_windows else None
            if window is None:
                raise UIInspectionError("No active window was found.")
        else:
            candidates = desktop.windows()
            requested = title.strip().casefold()
            exact_matches = [
                item for item in candidates
                if _window_title(item).casefold() == requested
            ]
            if exact_matches:
                matches = exact_matches
            else:
                # Partial matching makes titles practical to use when apps add
                # document names or unsaved markers around their app name.
                matches = [
                    item for item in candidates
                    if requested in _window_title(item).casefold()
                ]
            if len(matches) > 1:
                titles = sorted(_window_title(item) for item in matches)
                raise UIInspectionError(
                    "Multiple windows matched "
                    f"'{title.strip()}': " + ", ".join(titles)
                )
            if not matches:
                raise UIInspectionError(f"No open window matched: {title.strip()}")
            window = matches[0]

        actual_title = _window_title(window) or "Untitled window"
        controls = []
        truncated = False
        try:
            descendants = window.descendants()
        except Exception as error:
            raise UIInspectionError(
                f"Could not inspect window controls: {error}"
            ) from error

        for control in descendants:
            try:
                item = _describe_control(
                    control,
                    actual_title,
                    include_unnamed=include_unnamed,
                )
            except Exception:
                continue
            if item is None:
                continue
            if len(controls) >= max_controls:
                truncated = True
                break
            controls.append(item)

        return {
            "window": actual_title,
            "control_count": len(controls),
            "truncated": truncated,
            "controls": controls,
        }
    except UIInspectionError:
        raise
    except Exception as error:
        raise UIInspectionError(
            f"Windows UI inspection failed: {error}"
        ) from error
