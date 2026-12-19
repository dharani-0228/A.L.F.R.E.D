"""Local OCR helpers for reading text visible on ALFRED's screen.

OCR runs locally through the Tesseract executable. Captures are kept in memory;
this module does not save screenshots or send them to a cloud service.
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

    return pytesseract


def read_text_from_image(image, language: str = "eng") -> list[dict]:
    """Extract visible words and their screen-relative bounding boxes from an image."""
    if image is None:
        raise ScreenVisionError("No image was supplied for OCR.")
    if not isinstance(language, str) or not language.strip():
        raise ScreenVisionError("Provide a valid Tesseract language code.")

    try:
        pytesseract = _get_ocr_engine()
        data = pytesseract.image_to_data(
            image,
            lang=language.strip(),
            output_type=pytesseract.Output.DICT,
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
        except (TypeError, ValueError, KeyError, IndexError):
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
        })

    return results


def read_screen_text(language: str = "eng", region=None) -> list[dict]:
    """Capture the screen (or a region) and locally extract visible text."""
    try:
        from computer.desktop_control import capture_screen
        image = capture_screen() if region is None else _capture_region(region)
        return read_text_from_image(image, language=language)
    except ScreenVisionError:
        raise
    except Exception as error:
        raise ScreenVisionError(f"Could not read screen text: {error}") from error


def _capture_region(region):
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
        screen_width, screen_height = _get_pyautogui().size()
    except Exception as error:
        raise ScreenVisionError(f"Could not validate the screen region: {error}") from error

    if left + width > screen_width or top + height > screen_height:
        raise ScreenVisionError("The requested region extends beyond the screen.")

    try:
        from computer.desktop_control import _get_pyautogui
        return _get_pyautogui().screenshot(region=(left, top, width, height))
    except Exception as error:
        raise ScreenVisionError(f"Could not capture the requested screen region: {error}") from error


def find_text_on_screen(query: str, language: str = "eng") -> list[dict]:
    """Find OCR words containing a case-insensitive query; does not click them."""
    if not isinstance(query, str) or not query.strip():
        raise ScreenVisionError("Enter the text you want to find on the screen.")

    wanted = query.casefold().strip()
    return [
        item for item in read_screen_text(language=language)
        if wanted in item["text"].casefold()
    ]
