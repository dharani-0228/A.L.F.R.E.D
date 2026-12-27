"""Find user files and folders by name without traversing protected locations."""
import os
from pathlib import Path
from computer.file_access import (
    _is_excluded_directory, _is_sensitive_name, _is_sensitive_path,
    _is_on_allowed_drive, FileAccessError, open_file, get_search_roots,
)


def search_roots(include_drives=True):
    """Prefer the user profile; optionally include shallow C: and D: searches."""
    roots = []
    home = Path.home()
    if home.is_dir() and _is_on_allowed_drive(home):
        roots.append(home)
    if include_drives and os.name == "nt":
        for root in get_search_roots():
            if root not in roots:
                roots.append(root)
    return roots


def find_items(name, kind=None, roots=None, limit=20, include_drives=True, partial=False):
    """Find exact names (or file stems), preferring bounded user-area searches."""
    if not isinstance(name, str) or not name.strip():
        return []
    if kind not in (None, "file", "folder"):
        raise ValueError("kind must be 'file', 'folder', or None")
    if type(limit) is not int or not 1 <= limit <= 100:
        raise ValueError("limit must be between 1 and 100")
    query = name.strip().casefold()
    use_default_roots = roots is None
    search_paths = [Path(root) for root in (
        search_roots(include_drives=include_drives) if use_default_roots else roots
    )]
    matches = {}

    # Make ALFRED's own project directory discoverable by its actual folder name,
    # even when it is outside the Windows user profile.
    if use_default_roots and kind != "file":
        project_root = Path(__file__).resolve().parents[1]
        if query in {project_root.name.casefold(), "alfred", "a.l.f.r.e.d"} and project_root.is_dir():
            matches[os.path.normcase(str(project_root))] = project_root

    visited = set()
    for root in search_paths:
        if not root.is_dir():
            continue
        # Home can be searched more deeply. Drive-root fallback is deliberately
        # shallow and bounded to avoid freezing the assistant on large disks.
        max_depth = 20 if root == Path.home() else 12
        visited_count = 0
        for current_root, directories, files in os.walk(
            root, topdown=True, followlinks=False, onerror=lambda _error: None
        ):
            current_path = Path(current_root)
            key = os.path.normcase(str(current_path))
            if key in visited:
                directories[:] = []
                continue
            visited.add(key)
            visited_count += 1

            depth = len(current_path.parts) - len(root.parts)
            directories[:] = sorted(
                (directory for directory in directories
                 if not _is_excluded_directory(directory)
                 and not (current_path / directory).is_symlink()),
                key=str.casefold,
            )
            searchable_directories = list(directories)
            if depth >= max_depth or visited_count >= 25000:
                directories[:] = []

            candidates = []
            if kind != "file":
                candidates.extend((directory, True) for directory in searchable_directories)
            if kind != "folder":
                candidates.extend((filename, False) for filename in sorted(files, key=str.casefold))

            for entry, is_dir in candidates:
                if _is_sensitive_name(entry) or entry.startswith("."):
                    continue
                path = current_path / entry
                if (entry.casefold() == query or (not is_dir and path.stem.casefold() == query)
                    or (partial and query in entry.casefold())):
                    matches[os.path.normcase(str(path))] = path
                    if len(matches) >= limit:
                        return list(matches.values())
            if visited_count >= 25000:
                break
    return list(matches.values())


def open_item(path):
    """Open an existing user-selected file or folder on an allowed drive."""
    try:
        target = Path(path).expanduser().resolve(strict=True)
    except (OSError, ValueError, RuntimeError) as error:
        raise FileAccessError(f"Cannot resolve that path: {error}") from error
    if os.name != "nt" or not _is_on_allowed_drive(target):
        raise FileAccessError("Only available local drive paths are supported.")
    if _is_sensitive_path(target):
        raise FileAccessError("That path is protected.")
    if target.is_file():
        return open_file(str(target))
    if not target.is_dir():
        raise FileAccessError("That path is not a file or folder.")
    try:
        os.startfile(str(target))
    except OSError as error:
        raise FileAccessError(f"Windows could not open the folder: {error}") from error
    return f"Opening {target}."


def parse_item_request(name):
    """Accept 'folder NAME', 'NAME folder', and equivalent file forms."""
    if not isinstance(name, str):
        return None, ""
    name = name.strip().strip('"').strip()
    lower = name.casefold()
    for kind in ("folder", "file"):
        if lower.startswith(kind + " "):
            return kind, name[len(kind) + 1:].strip().strip('"')
        if lower.endswith(" " + kind):
            return kind, name[:-len(kind) - 1].strip().strip('"')
    return None, name
