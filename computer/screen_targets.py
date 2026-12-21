"""Read-only target identification from a single local screen report.

UI names and OCR are evidence, not permission or proof of clickability.
Never invokes controls or sends screen data to a model.
"""
import re
import unicodedata

ACTION_TYPES = {"button", "menuitem", "hyperlink", "checkbox", "combobox", "edit"}


def _tokens(value):
    return tuple(re.findall(r"\w+", unicodedata.normalize("NFKC", str(value)).casefold()))


def _match(query, name):
    q, n = _tokens(query), _tokens(name)
    if not q or not n:
        return 0
    if q == n:
        return 100
    if any(n[i:i + len(q)] == q for i in range(len(n) - len(q) + 1)):
        return 75
    return 0


def _bounds(value):
    if not isinstance(value, dict):
        return None
    x, y = value.get("center_x"), value.get("center_y")
    if type(x) is not int or type(y) is not int:
        return None
    return {"center_x": x, "center_y": y}


def identify_targets(report, query, *, control_type=None, limit=5):
    """Rank named UI controls and OCR lines; return ambiguity, never act.

    Scores describe textual match quality, not probability of click success.
    A type filter applies only to UI controls, so OCR cannot establish a type.
    """
    if not isinstance(query, str) or not _tokens(query):
        raise ValueError("Enter a target name.")
    if type(limit) is not int or not 1 <= limit <= 20:
        raise ValueError("limit must be between 1 and 20.")
    if control_type is not None and not isinstance(control_type, str):
        raise ValueError("control_type must be text.")
    wanted_type = (control_type or "").casefold().strip()
    candidates = []
    window = report.get("window") or {}
    if window.get("status") == "ok":
        for c in window.get("controls") or []:
            if not isinstance(c, dict):
                continue
            kind = str(c.get("control_type") or "").casefold()
            if kind not in ACTION_TYPES or c.get("enabled") is not True:
                continue
            if wanted_type and kind != wanted_type:
                continue
            name = c.get("name") or ""
            score = _match(query, name)
            if score:
                candidates.append({"name": name, "type": kind, "source": "ui",
                                   "score": score, "bounds": _bounds(c.get("bounds"))})
    ocr = report.get("ocr") or {}
    if not wanted_type and ocr.get("status") == "ok":
        for line in ocr.get("lines") or []:
            if not isinstance(line, dict):
                continue
            name = line.get("text") or ""
            score = _match(query, name)
            if not score:
                continue
            x, y = line.get("center_x"), line.get("center_y")
            bounds = _bounds({"center_x": x, "center_y": y})
            # Do not double count the same label at the same location.
            if any(_tokens(c["name"]) == _tokens(name) and c["bounds"] == bounds
                   and bounds is not None for c in candidates):
                continue
            candidates.append({"name": name, "type": None, "source": "ocr",
                               "score": score, "bounds": bounds})
    candidates.sort(key=lambda c: (-c["score"], c["source"] != "ui",
                                   c["name"].casefold(),
                                   (c["bounds"] or {}).get("center_y", 0),
                                   (c["bounds"] or {}).get("center_x", 0)))
    best = candidates[0]["score"] if candidates else None
    return {"query": query, "candidates": candidates[:limit],
            "ambiguous": sum(c["score"] == best for c in candidates) > 1,
            "truncated": len(candidates) > limit or bool(window.get("truncated")),
            "read_only": True}
