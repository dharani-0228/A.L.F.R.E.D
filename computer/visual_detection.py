"""Local visual template matching for recognising known screen icons.

This is reference-image matching, not general object recognition. Reference
images must be placed directly in computer/templates/. Screenshots are kept
in memory; this module never clicks, saves, or uploads them.
"""

from __future__ import annotations

import math
from pathlib import Path


class VisualDetectionError(Exception):
    """Raised when a reference image or visual-matching operation is invalid."""


TEMPLATE_DIRECTORY = Path(__file__).resolve().parent / "templates"
_ALLOWED_IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".bmp"}
_MAX_TEMPLATE_BYTES = 5 * 1024 * 1024


def _load_dependencies():
    """Load optional OpenCV and NumPy only when visual matching is requested."""
    try:
        import cv2
        import numpy as np
    except ImportError as error:
        raise VisualDetectionError(
            "Visual matching is not installed. Run: "
            "python -m pip install -r requirements-desktop.txt"
        ) from error
    return cv2, np


def _resolve_template(template_name: str) -> Path:
    """Resolve one image directly inside the trusted templates directory."""
    if not isinstance(template_name, str) or not template_name.strip():
        raise VisualDetectionError("Provide the exact name of a reference image.")
    if Path(template_name).name != template_name or template_name in {".", ".."}:
        raise VisualDetectionError("Use only a file name, not a folder or full path.")

    candidate = TEMPLATE_DIRECTORY / template_name
    if candidate.suffix.casefold() not in _ALLOWED_IMAGE_EXTENSIONS:
        raise VisualDetectionError("Reference images must be PNG, JPG, JPEG, or BMP files.")

    try:
        resolved = candidate.resolve(strict=True)
    except OSError as error:
        raise VisualDetectionError(
            f"Reference image not found in computer/templates/: {template_name}"
        ) from error

    if resolved.parent != TEMPLATE_DIRECTORY.resolve():
        raise VisualDetectionError("Reference images must stay inside computer/templates/.")
    if not resolved.is_file():
        raise VisualDetectionError("The reference image must be a regular file.")
    if resolved.stat().st_size > _MAX_TEMPLATE_BYTES:
        raise VisualDetectionError("Reference images must be 5 MB or smaller.")
    return resolved


def find_template_in_image(
    image,
    template_name: str,
    threshold: float = 0.88,
    region_offset: tuple[int, int] = (0, 0),
) -> dict:
    """Find the strongest occurrence of a saved reference image in a screenshot.

    The returned coordinates are screen coordinates when region_offset is the
    top-left position of a cropped screenshot. A match is only a suggestion;
    callers must not treat it as proof that clicking is safe.
    """
    if image is None or not hasattr(image, "convert") or not hasattr(image, "size"):
        raise VisualDetectionError("A valid screenshot image is required.")
    if (
        isinstance(threshold, bool)
        or not isinstance(threshold, (int, float))
        or not math.isfinite(threshold)
        or not 0.0 <= threshold <= 1.0
    ):
        raise VisualDetectionError("Matching threshold must be between 0.0 and 1.0.")
    if (
        not isinstance(region_offset, (tuple, list))
        or len(region_offset) != 2
        or any(isinstance(value, bool) or not isinstance(value, int) or value < 0
               for value in region_offset)
    ):
        raise VisualDetectionError("Region offset must contain two non-negative whole numbers.")

    template_path = _resolve_template(template_name)
    cv2, np = _load_dependencies()

    try:
        template = cv2.imread(str(template_path), cv2.IMREAD_GRAYSCALE)
        if template is None:
            raise VisualDetectionError("OpenCV could not decode the reference image.")

        screen_width, screen_height = image.size
        screen = np.asarray(image.convert("RGB"))
        gray_screen = cv2.cvtColor(screen, cv2.COLOR_RGB2GRAY)

        template_height, template_width = template.shape[:2]
        if template_width < 1 or template_height < 1:
            raise VisualDetectionError("The reference image has invalid dimensions.")
        if template_width > screen_width or template_height > screen_height:
            raise VisualDetectionError("The reference image is larger than the captured screen.")

        scores = cv2.matchTemplate(gray_screen, template, cv2.TM_CCOEFF_NORMED)
        _minimum, maximum, _minimum_location, maximum_location = cv2.minMaxLoc(scores)
        confidence = float(maximum)
        if not math.isfinite(confidence):
            raise VisualDetectionError(
                "The image match was inconclusive. Use a reference image with visible detail."
            )

        left = int(maximum_location[0]) + region_offset[0]
        top = int(maximum_location[1]) + region_offset[1]
        found = confidence >= threshold

        return {
            "found": found,
            "template": template_name,
            "confidence": round(confidence, 4),
            "threshold": float(threshold),
            "bounds": (
                {
                    "left": left,
                    "top": top,
                    "width": int(template_width),
                    "height": int(template_height),
                }
                if found else None
            ),
            "center": (
                {
                    "x": left + int(template_width) // 2,
                    "y": top + int(template_height) // 2,
                }
                if found else None
            ),
        }
    except VisualDetectionError:
        raise
    except Exception as error:
        raise VisualDetectionError(
            f"Local visual matching failed: {type(error).__name__}: {error}"
        ) from error


def find_template_on_screen(
    template_name: str,
    threshold: float = 0.88,
    region=None,
) -> dict:
    """Capture the full screen or a region and locate a known reference image."""
    try:
        if region is None:
            from computer.desktop_control import capture_screen
            image = capture_screen()
            offset = (0, 0)
        else:
            from computer.screen_vision import capture_screen_region
            image = capture_screen_region(region)
            offset = (region[0], region[1])

        return find_template_in_image(
            image,
            template_name,
            threshold=threshold,
            region_offset=offset,
        )
    except VisualDetectionError:
        raise
    except Exception as error:
        raise VisualDetectionError(f"Could not capture the screen for visual matching: {error}") from error
