"""Find user files and folders by name without traversing protected locations."""
import os
from pathlib import Path
from computer.file_access import (
    _is_excluded_directory, _is_sensitive_name, _is_sensitive_path,
    _is_on_allowed_drive, FileAccessError, open_file,
)


def search_roots():
    roots = []
    home = Path.home()
    if home.is_dir():
        roots.append(home)
    if os.name == "nt":
        for letter in ("C", "D"):
            root = Path(letter + ":\\")
            if root.is_dir():
                roots.append(root)
    return roots


def find_items(name, kind=None, roots=None, limit=20):
    """Exact case-insensitive name or stem; return matches, never guess."""
    query = name.strip().casefold()
    if not query:
        return []
    matches = {}
    visited = set()
    for root in (search_roots() if roots is None else roots):
        root = Path(root)
        for current, dirs, files in os.walk(root, topdown=True, followlinks=False):
            dirs[:] = [d for d in dirs if not _is_excluded_directory(d)
                       and not (Path(current) / d).is_symlink()]
            current_path = Path(current)
            key = os.path.normcase(str(current_path))
            if key in visited:
                dirs[:] = []
                continue
            visited.add(key)
            candidates = []
            if kind != "file":
                candidates.extend((d, True) for d in dirs)
            if kind != "folder":
                candidates.extend((f, False) for f in files)
            for entry, is_dir in candidates:
                p = current_path / entry
                if _is_sensitive_name(entry) or entry.startswith("."):
                    continue
                if entry.casefold() == query or (not is_dir and p.stem.casefold() == query):
                    matches[os.path.normcase(str(p))] = p
                    if len(matches) >= limit:
                        return list(matches.values())
    return list(matches.values())


def open_item(path):
    """Open an existing user-selected file or folder on an allowed drive."""
    try:
        p = Path(path).expanduser().resolve(strict=True)
    except (OSError, ValueError, RuntimeError) as exc:
        raise FileAccessError(f"Cannot resolve that path: {exc}") from exc
    if os.name != "nt" or not _is_on_allowed_drive(p):
        raise FileAccessError("Only local C: and D: paths are supported.")
    if _is_sensitive_path(p):
        raise FileAccessError("That path is protected.")
    if p.is_file():
        return open_file(str(p))
    if not p.is_dir():
        raise FileAccessError("That path is not a file or folder.")
    try:
        os.startfile(str(p))
    except OSError as exc:
        raise FileAccessError(f"Windows could not open the folder: {exc}") from exc
    return f"Opening {p}."


def parse_item_request(name):
    """Accept 'folder NAME', 'NAME folder', and equivalent file forms."""
    name = name.strip().strip('"').strip()
    lower = name.casefold()
    for kind in ("folder", "file"):
        if lower.startswith(kind + " "):
            return kind, name[len(kind) + 1:].strip().strip('"')
        if lower.endswith(" " + kind):
            return kind, name[:-len(kind) - 1].strip().strip('"')
    return None, name
