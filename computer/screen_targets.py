"""Read-only matching of named Windows interface controls."""


def find_screen_targets(report: dict, query: str) -> dict:
    """Find exact or partial name matches; never invoke a control."""
    if not isinstance(query, str) or not query.strip():
        raise ValueError("Enter a control name to find.")
    query = query.strip().casefold()
    window = report.get("window") or {}
    result = {"status": "unavailable", "window": window.get("window"),
              "matches": [], "truncated": bool(window.get("truncated"))}
    if window.get("status") != "ok":
        return result
    exact, partial = [], []
    for control in window.get("controls", []):
        if not isinstance(control, dict) or control.get("enabled") is not True:
            continue
        name = str(control.get("name") or "").strip()
        if not name or control.get("visible") is False:
            continue
        bounds = control.get("bounds")
        if not isinstance(bounds, dict) or not all(isinstance(bounds.get(k), int) for k in ("left", "top", "right", "bottom")):
            continue
        if bounds["right"] <= bounds["left"] or bounds["bottom"] <= bounds["top"]:
            continue
        if query not in name.casefold():
            continue
        item = {"name": name, "control_type": control.get("control_type", "Unknown"), "bounds": bounds}
        (exact if name.casefold() == query else partial).append(item)
    result.update(status="ok", matches=exact + partial)
    return result


def format_target_results(result: dict) -> str:
    if result["status"] != "ok":
        return "I couldn't inspect the active window."
    matches = result["matches"]
    lines = [f"Window: {result.get('window') or 'Unknown'}"]
    if not matches:
        lines.append("No matching enabled named controls found.")
    for item in matches:
        b = item["bounds"]
        lines.append(f"- {item['control_type']}: {item['name']} at ({(b['left'] + b['right']) // 2}, {(b['top'] + b['bottom']) // 2})")
    if result.get("truncated"):
        lines.append("The window control list was incomplete; other matches may exist.")
    lines.append("Read-only result; no control was clicked.")
    return "\\n".join(lines)
