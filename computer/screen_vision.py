"""Local OCR helpers for reading and locating text on ALFRED's screen.

Tesseract OCR runs locally. Screenshots stay in memory and are not uploaded.
OCR provides text and approximate locations; it does not prove that a region
is a clickable control.
"""

from __future__ import annotations

import math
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
        standard_windows_path = Path(
            r"C:\Program Files\Tesseract-OCR\tesseract.exe"
        )
        if standard_windows_path.is_file():
            pytesseract.pytesseract.tesseract_cmd = str(standard_windows_path)
    return pytesseract


def _prepare_ocr_image(image, scale_factor: float = 1.5):
    """Improve screenshot readability without modifying the original image.

    Grayscale conversion and automatic contrast help with light/dark UI themes.
    Small screenshots are enlarged for OCR, with a 3,200-pixel longest-edge
    ceiling to prevent excessive memory use on high-resolution displays.
    If Pillow cannot process an image, the original is returned so OCR can
    still make a best effort.
    """
    if not hasattr(image, "convert") or not hasattr(image, "size"):
        return image

    try:
        from PIL import Image, ImageOps

        prepared = image.convert("L")
        width, height = prepared.size
        if width < 1 or height < 1:
            return image

        # Upscale only; never downscale a high-resolution screenshot.
        scale = max(1.0, min(float(scale_factor), 3200 / max(width, height)))
        if scale > 1.001:
            resampling = getattr(getattr(Image, "Resampling", Image), "LANCZOS")
            prepared = prepared.resize(
                (max(1, round(width * scale)), max(1, round(height * scale))),
                resample=resampling,
            )
        return ImageOps.autocontrast(prepared, cutoff=1)
    except Exception:
        # Image enhancement is optional: the original screenshot is still
        # useful to Tesseract and should not cause screen reading to fail.
        return image


def read_text_from_image(
    image,
    language: str = "eng",
    min_confidence: float = 0,
    *,
    psm: int = 3,
    preprocess: bool = True,
    scale_factor: float = 1.5,
    coordinate_offset: tuple[int, int] = (0, 0),
) -> list[dict]:
    """Extract words, confidence scores, line IDs and bounding boxes from an image.

    PSM 3 keeps Tesseract's automatic page segmentation as the default.
    Use PSM 11 for sparse desktop interfaces with text scattered around
    the screen. Coordinates refer to the original screenshot, not the
    internally enlarged OCR image.
    """
    if image is None:
        raise ScreenVisionError("No image was supplied for OCR.")
    if not isinstance(language, str) or not language.strip():
        raise ScreenVisionError("Provide a valid Tesseract language code.")
    if (
        isinstance(min_confidence, bool)
        or not isinstance(min_confidence, (int, float))
        or not math.isfinite(min_confidence)
        or not 0 <= min_confidence <= 100
    ):
        raise ScreenVisionError("Minimum OCR confidence must be between 0 and 100.")
    if isinstance(psm, bool) or not isinstance(psm, int) or not 0 <= psm <= 13:
        raise ScreenVisionError(
            "Tesseract page segmentation mode must be a whole number from 0 to 13."
        )
    if not isinstance(preprocess, bool):
        raise ScreenVisionError("preprocess must be True or False.")
    if (
        isinstance(scale_factor, bool)
        or not isinstance(scale_factor, (int, float))
        or not math.isfinite(scale_factor)
        or not 1.0 <= scale_factor <= 3.0
    ):
        raise ScreenVisionError("OCR scale factor must be between 1.0 and 3.0.")

    if (
        not isinstance(coordinate_offset, (tuple, list))
        or len(coordinate_offset) != 2
        or any(
            isinstance(value, bool) or not isinstance(value, int) or value < 0
            for value in coordinate_offset
        )
    ):
        raise ScreenVisionError(
            "Coordinate offset must contain two non-negative whole numbers."
        )

    ocr_image = _prepare_ocr_image(image, scale_factor) if preprocess else image
    scale_x = scale_y = 1.0
    try:
        original_width, original_height = image.size
        processed_width, processed_height = ocr_image.size
        if original_width > 0 and original_height > 0:
            scale_x = processed_width / original_width
            scale_y = processed_height / original_height
    except (AttributeError, TypeError, ValueError, ZeroDivisionError):
        pass
    offset_x, offset_y = coordinate_offset

    try:
        pytesseract = _get_ocr_engine()
        data = pytesseract.image_to_data(
            ocr_image,
            lang=language.strip(),
            output_type=pytesseract.Output.DICT,
            config=f"--psm {psm}",
        )
    except ScreenVisionError:
        raise
    except Exception as error:
        raise ScreenVisionError(
            "Local OCR failed. Check that the Tesseract OCR engine and language "
            f"data are installed. Details: {error}"
        ) from error

    if not isinstance(data, dict):
        raise ScreenVisionError("Tesseract returned an unexpected OCR result.")

    count = len(data.get("text", []))
    results = []
    for index in range(count):
        try:
            text = str(data["text"][index]).strip()
            if not text:
                continue
            confidence = float(data["conf"][index])
            left = round(int(data["left"][index]) / scale_x) + offset_x
            top = round(int(data["top"][index]) / scale_y) + offset_y
            width = max(1, round(int(data["width"][index]) / scale_x))
            height = max(1, round(int(data["height"][index]) / scale_y))
            block_num = int(data.get("block_num", [0] * count)[index])
            par_num = int(data.get("par_num", [0] * count)[index])
            line_num = int(data.get("line_num", [0] * count)[index])
        except (TypeError, ValueError, KeyError, IndexError):
            continue

        if (
            not math.isfinite(confidence)
            or confidence < min_confidence
            or width <= 0
            or height <= 0
        ):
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
            raise ScreenVisionError(
                "An OCR word is missing valid position or text data."
            ) from error
        if not math.isfinite(confidence):
            continue
        if not text or width <= 0 or height <= 0:
            continue
        groups.setdefault(key, []).append({
            "text": text,
            "left": left,
            "top": top,
            "width": width,
            "height": height,
            "confidence": confidence,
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
            "confidence": round(
                sum(item["confidence"] for item in items) / len(items), 1
            ),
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


def read_screen_text(
    language: str = "eng",
    region=None,
    min_confidence: float = 0,
    *,
    psm: int = 3,
) -> list[dict]:
    """Capture the screen (or region) and locally extract visible words."""
    try:
        image = capture_screen_region(region) if region is not None else _capture_screen()
        offset = (region[0], region[1]) if region is not None else (0, 0)
        return read_text_from_image(
            image,
            language=language,
            min_confidence=min_confidence,
            psm=psm,
            coordinate_offset=offset,
        )
    except ScreenVisionError:
        raise
    except Exception as error:
        raise ScreenVisionError(f"Could not read screen text: {error}") from error


def read_screen_layout_from_image(
    image,
    language: str = "eng",
    min_confidence: float = 0,
    *,
    psm: int = 3,
    coordinate_offset: tuple[int, int] = (0, 0),
) -> dict:
    """Return words, readable lines, and confidence diagnostics for an image."""
    words = read_text_from_image(
        image,
        language=language,
        min_confidence=min_confidence,
        psm=psm,
        coordinate_offset=coordinate_offset,
    )
    lines = group_words_into_lines(words)
    confidences = [
        float(word["confidence"])
        for word in words
        if isinstance(word.get("confidence"), (int, float))
        and math.isfinite(float(word["confidence"]))
    ]
    image_size = None
    size = getattr(image, "size", None)
    if isinstance(size, (tuple, list)) and len(size) == 2:
        image_size = {"width": int(size[0]), "height": int(size[1])}

    return {
        "word_count": len(words),
        "line_count": len(lines),
        "average_confidence": (
            round(sum(confidences) / len(confidences), 1) if confidences else None
        ),
        "image_size": image_size,
        "text": "\n".join(line["text"] for line in lines),
        "words": words,
        "lines": lines,
    }


def read_screen_layout(
    language: str = "eng",
    region=None,
    min_confidence: float = 0,
    *,
    psm: int = 3,
) -> dict:
    """Capture once and return a structured screen-text layout grouped into lines."""
    try:
        image = capture_screen_region(region) if region is not None else _capture_screen()
        offset = (region[0], region[1]) if region is not None else (0, 0)
        return read_screen_layout_from_image(
            image,
            language=language,
            min_confidence=min_confidence,
            psm=psm,
            coordinate_offset=offset,
        )
    except ScreenVisionError:
        raise
    except Exception as error:
        raise ScreenVisionError(f"Could not read screen layout: {error}") from error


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
        raise ScreenVisionError(
            f"Could not capture the requested screen region: {error}"
        ) from error


def find_text_on_screen(
    query: str,
    language: str = "eng",
    min_confidence: float = 0,
    *,
    region=None,
    match_case: bool = False,
) -> list[dict]:
    """Find text phrases within OCR lines and return their approximate screen boxes."""
    if not isinstance(query, str) or not query.strip():
        raise ScreenVisionError("Enter the text you want to find on the screen.")
    if not isinstance(match_case, bool):
        raise ScreenVisionError("match_case must be True or False.")

    wanted = " ".join(query.split())
    lines = read_screen_layout(
        language=language,
        region=region,
        min_confidence=min_confidence,
    )["lines"]

    if not match_case:
        wanted = wanted.casefold()
        return [
            line for line in lines
            if wanted in " ".join(line["text"].split()).casefold()
        ]
    return [
        line for line in lines
        if wanted in " ".join(line["text"].split())
    ]
