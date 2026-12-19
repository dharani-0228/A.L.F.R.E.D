"""Combined, local, read-only understanding of the current Windows screen.

One screenshot is captured and reused for OCR and known-template matching.
Windows UI Automation is queried separately so it can still work if screen
capture or OCR is unavailable. Nothing is clicked, typed, saved, or uploaded.
"""

from __future__ import annotations


def understand_screen(max_lines: int = 40, max_controls: int = 80) -> dict:
    """Collect OCR lines, active-window controls, and known icon matches.

    Each layer reports its own status. A failure in one optional layer does
    not prevent the other layers from returning useful information.
    """
    if isinstance(max_lines, bool) or not isinstance(max_lines, int) or not 1 <= max_lines <= 200:
        raise ValueError("max_lines must be a whole number from 1 to 200.")
    if isinstance(max_controls, bool) or not isinstance(max_controls, int) or not 1 <= max_controls <= 200:
        raise ValueError("max_controls must be a whole number from 1 to 200.")

    report = {
        "screenshot_available": False,
        "ocr": {"status": "unavailable", "word_count": 0, "line_count": 0, "lines": []},
        "window": {"status": "unavailable", "window": None, "control_count": 0, "controls": []},
        "icons": {"status": "unavailable", "templates_checked": 0, "matches": []},
    }

    image = None
    try:
        from computer.desktop_control import capture_screen
        image = capture_screen()
        report["screenshot_available"] = True
    except Exception as error:
        message = f"{type(error).__name__}: {error}"
        report["ocr"].update({"status": "error", "error": message})
        report["icons"].update({"status": "error", "error": message})

    if image is not None:
        try:
            from computer.screen_vision import read_text_from_image, group_words_into_lines
            words = read_text_from_image(image)
            lines = group_words_into_lines(words)
            report["ocr"] = {
                "status": "ok" if lines else "empty",
                "word_count": len(words),
                "line_count": len(lines),
                "lines": lines[:max_lines],
                "truncated": len(lines) > max_lines,
            }
        except Exception as error:
            report["ocr"].update({
                "status": "error",
                "error": f"{type(error).__name__}: {error}",
            })

        try:
            from computer.visual_detection import (
                TEMPLATE_DIRECTORY,
                _ALLOWED_IMAGE_EXTENSIONS,
                find_template_in_image,
            )
            if not TEMPLATE_DIRECTORY.is_dir():
                report["icons"]["status"] = "no_templates"
            else:
                templates = sorted(
                    path.name for path in TEMPLATE_DIRECTORY.iterdir()
                    if path.suffix.casefold() in _ALLOWED_IMAGE_EXTENSIONS
                    and path.is_file()
                )[:20]
                if not templates:
                    report["icons"]["status"] = "no_templates"
                else:
                    matches = []
                    errors = []
                    checked = 0
                    for name in templates:
                        checked += 1
                        try:
                            result = find_template_in_image(image, name)
                            if result["found"]:
                                matches.append(result)
                        except Exception as error:
                            errors.append(f"{name}: {type(error).__name__}: {error}")
                            # Missing optional OpenCV support affects every template.
                            if "not installed" in str(error).casefold():
                                break
                    report["icons"] = {
                        "status": "ok" if not errors else ("error" if not matches else "partial"),
                        "templates_checked": checked,
                        "matches": matches,
                    }
                    if errors:
                        report["icons"]["errors"] = errors[:5]
        except Exception as error:
            report["icons"].update({
                "status": "error",
                "error": f"{type(error).__name__}: {error}",
            })

    try:
        from computer.ui_inspection import inspect_window
        result = inspect_window(max_controls=max_controls)
        report["window"] = {
            "status": "ok",
            "window": result["window"],
            "control_count": result["control_count"],
            "controls": result["controls"],
            "truncated": result["truncated"],
        }
    except Exception as error:
        report["window"].update({
            "status": "error",
            "error": f"{type(error).__name__}: {error}",
        })

    return report
