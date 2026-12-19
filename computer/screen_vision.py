"""Local OCR helpers for reading and locating text on ALFRED's screen.

Tesseract OCR runs locally. Screenshots stay in memory and are not uploaded.
OCR provides text and approximate locations; it does not prove that a region
is a clickable control.
"""

from __future__ import annotations

import os
from pathlib import Path


class ScreenVisionError(Exception):
    """Raised when screen capture or local OCR is unavailable."""


def _get_ocr_engine():
    """Load pytesseract lazily and apply an optional Tesseract executable path."""
    try:
        import pytesseract
    except ImportError as error:
        raise ScreenVisionError(
            "OCR support is not installed. Run: "
            "python -m pip install -r requirements-desktop.txt"
        ) from error

    executable = os.getenv("TESSERACT_CMD")
    if executable:
        if not Path(executable).is_file():
            raise ScreenVisionError(
                "TESSERACT_CMD does not point to an existing Tesseract executable."
            )
        pytesseract.pytesseract.tesseract_cmd = executable
    else:
        # Standard Windows installer location; avoids requiring the user to
        # re-enter a session-only environment variable in every new terminal.
        standard_windows_path = Path(
            r"C:\Program Files\Tesseract-OCR\tesseract.exe"
        )
        if standard_windows_path.is_file():
            pytesseract.pytesseract.tesseract_cmd = str(standard_windows_path)
    return pytesseract


def read_text_from_image(image, language: str = "eng", min_confidence: float = 0) -> list[dict]:
    """Extract words, confidence scores, line IDs and bounding boxes from an image."""
    if image is None:
        raise ScreenVisionError("No image was supplied for OCR.")
    if not isinstance(language, str) or not language.strip():
        raise ScreenVisionError("Provide a valid Tesseract language code.")
    if (
        isinstance(min_confidence, bool)
        or not isinstance(min_confidence, (int, float))
        or not 0 <= min_confidence <= 100
    ):
        raise ScreenVisionError("Minimum OCR confidence must be between 0 and 100.")

    try:
        pytesseract = _get_ocr_engine()
        data = pytesseract.image_to_data(
            image,
            lang=language.strip(),
            output_type=pytesseract.Output.DICT,
            config="--psm 3",
        )
    except ScreenVisionError:
        raise
    except Exception as error:
        raise ScreenVisionError(
            "Local OCR failed. Check that the Tesseract OCR engine and language "
            f"data are installed. Details: {error}"
        ) from error

    results = []
    count = len(data.get("text", []))
    for index in range(count):
        text = str(data["text"][index]).strip()
        if not text:
            continue
        try:
            confidence = float(data["conf"][index])
            left = int(data["left"][index])
            top = int(data["top"][index])
            width = int(data["width"][index])
            height = int(data["height"][index])
            block_num = int(data.get("block_num", [0] * count)[index])
            par_num = int(data.get("par_num", [0] * count)[index])
            line_num = int(data.get("line_num", [0] * count)[index])
        except (TypeError, ValueError, KeyError, IndexError):
            continue

        if confidence < min_confidence or width <= 0 or height <= 0:
            continue

        results.append({
            "text": text,
            "confidence": confidence,
            "left": left,
            "top": top,
            "width": width,
            "height": height,
            "center_x": left + width // 2,
            "center_y": top + height // 2,
            "block_num": block_num,
            "paragraph_num": par_num,
            "line_num": line_num,
        })

    return results


def group_words_into_lines(words: list[dict]) -> list[dict]:
    """Combine OCR words on the same Tesseract line into readable text regions."""
    if not isinstance(words, list):
        raise ScreenVisionError("OCR words must be supplied as a list.")

    groups = {}
    for word in words:
        try:
            key = (word["block_num"], word["paragraph_num"], word["line_num"])
            text = str(word["text"]).strip()
            left, top = int(word["left"]), int(word["top"])
            width, height = int(word["width"]), int(word["height"])
            confidence = float(word["confidence"])
        except (KeyError, TypeError, ValueError) as error:
            raise ScreenVisionError("An OCR word is missing valid position or text data.") from error
        if not text or width <= 0 or height <= 0:
            continue
        groups.setdefault(key, []).append({
            "text": text, "left": left, "top": top, "width": width,
            "height": height, "confidence": confidence,
        })

    lines = []
    for key, items in groups.items():
        items.sort(key=lambda item: item["left"])
        left = min(item["left"] for item in items)
        top = min(item["top"] for item in items)
        right = max(item["left"] + item["width"] for item in items)
        bottom = max(item["top"] + item["height"] for item in items)
        lines.append({
            "text": " ".join(item["text"] for item in items),
            "confidence": round(sum(item["confidence"] for item in items) / len(items), 1),
            "left": left,
            "top": top,
            "width": right - left,
            "height": bottom - top,
            "center_x": left + (right - left) // 2,
            "center_y": top + (bottom - top) // 2,
            "word_count": len(items),
            "block_num": key[0],
            "paragraph_num": key[1],
            "line_num": key[2],
        })

    return sorted(lines, key=lambda line: (line["top"], line["left"]))


def read_screen_text(language: str = "eng", region=None, min_confidence: float = 0) -> list[dict]:
    """Capture the screen (or region) and locally extract visible words."""
    try:
        image = capture_screen_region(region) if region is not None else _capture_screen()
        return read_text_from_image(image, language=language, min_confidence=min_confidence)
    except ScreenVisionError:
        raise
    except Exception as error:
        raise ScreenVisionError(f"Could not read screen text: {error}") from error


def read_screen_layout(language: str = "eng", region=None, min_confidence: float = 0) -> dict:
    """Return a structured screen-text layout grouped into lines."""
    words = read_screen_text(language, region, min_confidence)
    lines = group_words_into_lines(words)
    return {
        "word_count": len(words),
        "line_count": len(lines),
        "words": words,
        "lines": lines,
    }


def _capture_screen():
    from computer.desktop_control import capture_screen
    return capture_screen()


def capture_screen_region(region):
    """Capture a validated (left, top, width, height) screen region."""
    if (
        not isinstance(region, (tuple, list))
        or len(region) != 4
        or any(isinstance(value, bool) or not isinstance(value, int) for value in region)
    ):
        raise ScreenVisionError("Region must be four whole numbers: left, top, width, height.")

    left, top, width, height = region
    if left < 0 or top < 0 or width < 1 or height < 1:
        raise ScreenVisionError("Region coordinates and dimensions must be positive.")

    try:
        from computer.desktop_control import _get_pyautogui
        gui = _get_pyautogui()
        screen_width, screen_height = gui.size()
        if left + width > screen_width or top + height > screen_height:
            raise ScreenVisionError("The requested region extends beyond the screen.")
        return gui.screenshot(region=(left, top, width, height))
    except ScreenVisionError:
        raise
    except Exception as error:
        raise ScreenVisionError(f"Could not capture the requested screen region: {error}") from error


def find_text_on_screen(query: str, language: str = "eng", min_confidence: float = 0) -> list[dict]:
    """Find full text phrases within OCR lines; returns target boxes, never clicks."""
    if not isinstance(query, str) or not query.strip():
        raise ScreenVisionError("Enter the text you want to find on the screen.")

    wanted = " ".join(query.casefold().split())
    lines = read_screen_layout(language=language, min_confidence=min_confidence)["lines"]
    return [
        line for line in lines
        if wanted in " ".join(line["text"].casefold().split())
    ]
