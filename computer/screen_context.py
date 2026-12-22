"""Conservative, local summaries of screen inspection metadata.

These are observations, not proof of application state or permission to act.
"""

from collections import Counter


def summarize_screen_context(report: dict) -> dict:
    """Summarize available layers without reading fields or invoking controls."""
    window = report.get("window") or {}
    ocr = report.get("ocr") or {}
    icons = report.get("icons") or {}
    controls = window.get("controls", []) if window.get("status") == "ok" else []
    counts = Counter()
    actionable = []
    for control in controls:
        if not isinstance(control, dict):
            continue
        kind = str(control.get("control_type") or "Unknown")
        counts[kind] += 1
        if kind.casefold() in {"button", "menuitem", "hyperlink", "checkbox", "combobox"}:
            name = str(control.get("name") or "").strip()
            if name and control.get("enabled") is True:
                actionable.append({"name": name, "control_type": kind, "bounds": control.get("bounds")})
    return {
        "window_title": window.get("window") if window.get("status") == "ok" else None,
        "control_types": dict(sorted(counts.items())),
        "named_enabled_controls": actionable[:10],
        "controls_truncated": bool(window.get("truncated")) or len(actionable) > 10,
        "ocr_available": ocr.get("status") == "ok",
        "icon_matches": len(icons.get("matches", [])) if icons.get("status") in {"ok", "partial"} else None,
    }
