"""Safe, read-only file discovery and access for ALFRED on Windows."""

import os
from pathlib import Path

# Skip operating-system, application-cache, and credential directories.
EXCLUDED_DIRECTORY_NAMES = {
    "$recycle.bin",
    "system volume information",
    "windows",
    "program files",
    "program files (x86)",
    "programdata",
    "appdata",
    ".git",
    ".venv",
    "venv",
    "node_modules",
    "__pycache__",
    ".ssh",
    ".gnupg",
    ".aws",
    ".azure",
    ".kube",
}

SENSITIVE_NAME_PARTS = (
    ".env",
    "password",
    "credential",
    "secret",
    "token",
    "private_key",
    "id_rsa",
    "id_ed25519",
)

READABLE_EXTENSIONS = {
    ".txt", ".md", ".py", ".json", ".csv", ".log", ".yaml", ".yml",
    ".ini", ".toml", ".xml", ".html", ".css", ".js", ".ts", ".ps1",
    ".bat", ".sql", ".rst",
}
MAX_READ_BYTES = 1_000_000


class FileAccessError(Exception):
    """Raised when a requested file operation is not permitted or possible."""


_ALLOWED_DRIVE_LETTERS = ("C", "D")
_DRIVE_TYPE_FIXED = 3


def get_search_roots():
    """Return only available C: and D: drive roots; never scan other volumes."""
    if os.name != "nt":
        return []
    roots = []
    for letter in _ALLOWED_DRIVE_LETTERS:
        root = Path(f"{letter}:\\")
        if root.is_dir() and _is_fixed_local_drive(f"{letter}:"):
            roots.append(root)
    return roots


def _is_fixed_local_drive(drive):
    """Check the Windows drive type; removable and mapped volumes are excluded."""
    try:
        import ctypes

        root = f"{str(drive).rstrip(':\\')}:\\"
        return ctypes.windll.kernel32.GetDriveTypeW(root) == _DRIVE_TYPE_FIXED
    except (AttributeError, OSError, TypeError, ValueError):
        return False


def _is_sensitive_name(name):
    lowered = name.casefold()
    return any(part in lowered for part in SENSITIVE_NAME_PARTS)


def _is_sensitive_path(path):
    parts = Path(path).parts
    return any(
        _is_sensitive_name(part)
        or part.casefold() in EXCLUDED_DIRECTORY_NAMES
        or part.startswith(".")
        for part in parts
    )


def _is_excluded_directory(name):
    return (
        name.casefold() in EXCLUDED_DIRECTORY_NAMES
        or name.startswith(".")
        or _is_sensitive_name(name)
    )


def search_files(name, roots=None, max_results=20):
    """Find files by case-insensitive filename fragment; never changes files."""
    if not isinstance(name, str) or not name.strip():
        raise FileAccessError("Enter part of a file name to search for.")
    if (
        isinstance(max_results, bool)
        or not isinstance(max_results, int)
        or not 1 <= max_results <= 1000
    ):
        raise FileAccessError("max_results must be a whole number from 1 to 1,000.")
    query = name.strip().casefold()

    # Share the bounded storage walker with folder and launch discovery.
    from computer.item_discovery import find_items
    return [str(path) for path in find_items(
        query, kind="file", roots=roots, limit=max_results, partial=True
    )]



def _is_on_allowed_drive(path):
    """Allow paths only on available, fixed local C: or D: volumes."""
    if os.name != "nt":
        return False
    try:
        resolved = Path(path).resolve(strict=True)
    except (OSError, RuntimeError, ValueError):
        return False
    drive = resolved.drive.upper()
    if drive not in {f"{letter}:" for letter in _ALLOWED_DRIVE_LETTERS}:
        return False
    return _is_fixed_local_drive(drive)


def open_file(path):
    """Open an existing, non-sensitive file with its Windows-registered application."""
    target = Path(path).expanduser()
    if not target.exists() or not target.is_file():
        raise FileAccessError("That file does not exist or is not a regular file.")
    try:
        # Resolve links before applying drive and sensitive-path protections.
        target = target.resolve(strict=True)
    except OSError as error:
        raise FileAccessError(f"Windows could not resolve that file: {error}") from error
    if not _is_on_allowed_drive(target):
        raise FileAccessError("ALFRED can currently open files only from available local drives.")
    if _is_sensitive_path(target):
        raise FileAccessError(
            "I won't open a path inside a protected or hidden folder, or one whose name suggests it may contain credentials or secrets."
        )
    if os.name != "nt":
        raise FileAccessError("Opening files this way is supported on Windows only.")
    try:
        os.startfile(str(target))
    except OSError as error:
        raise FileAccessError(f"Windows could not open that file: {error}") from error
    return f"Opening {target}."


def read_text_file(path):
    """Read a small, supported text file; block likely secrets and binary files."""
    target = Path(path).expanduser()
    if not target.exists() or not target.is_file():
        raise FileAccessError("That file does not exist or is not a regular file.")
    try:
        # Resolve links before checking protections so a harmless-looking
        # shortcut cannot point into a protected folder or secret file.
        target = target.resolve(strict=True)
    except OSError as error:
        raise FileAccessError(f"Windows could not resolve that file: {error}") from error
    if not _is_on_allowed_drive(target):
        raise FileAccessError("ALFRED can currently read files only from available local drives.")
    if _is_sensitive_path(target):
        raise FileAccessError(
            "I won't read a path inside a protected or hidden folder, or one whose name suggests it may contain credentials or secrets."
        )
    if target.suffix.casefold() not in READABLE_EXTENSIONS:
        raise FileAccessError(
            "That file type is not enabled for text reading. I can read common text and code files."
        )
    try:
        file_size = target.stat().st_size
    except OSError as error:
        raise FileAccessError(f"Windows could not inspect that file: {error}") from error
    if file_size > MAX_READ_BYTES:
        raise FileAccessError("That file is larger than the 1 MB reading limit.")
    try:
        return target.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        raise FileAccessError("This file is not valid UTF-8 text, so I won't try to display it.")
    except OSError as error:
        raise FileAccessError(f"Windows could not read that file: {error}") from error
