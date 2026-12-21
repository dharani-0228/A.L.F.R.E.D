"""Discover and launch applications from Windows Start Menu shortcuts.

This deliberately limits discovery to Start Menu shortcuts. It does not scan
arbitrary folders or execute paths supplied by the user.
"""

import os
from pathlib import Path


def _start_menu_roots() -> list[Path]:
    """Return the current-user and all-users Start Menu Programs folders."""

    roots = []

    program_data = os.environ.get("PROGRAMDATA")
    app_data = os.environ.get("APPDATA")

    if program_data:
        roots.append(
            Path(program_data) / "Microsoft" / "Windows" / "Start Menu" / "Programs"
        )

    if app_data:
        roots.append(
            Path(app_data) / "Microsoft" / "Windows" / "Start Menu" / "Programs"
        )

    return [root for root in roots if root.is_dir()]


def discover_applications() -> list[str]:
    """List application names represented by Windows Start Menu .lnk shortcuts."""

    applications = {}

    for root in _start_menu_roots():
        try:
            shortcuts = root.rglob("*.lnk")
            for shortcut in shortcuts:
                try:
                    if shortcut.is_file():
                        name = shortcut.stem.strip()
                        if name:
                            applications.setdefault(name.casefold(), name)
                except OSError:
                    continue
        except OSError:
            continue

    return sorted(applications.values(), key=str.casefold)


def _normalize_app_name(name: str) -> str:
    """Normalize spoken and shortcut names without fuzzy guessing."""
    return " ".join(name.casefold().split())


def find_application_shortcut(application_name: str) -> Path | None:
    """Prefer exact names, then known aliases; never launch ambiguous matches."""
    if not isinstance(application_name, str) or not application_name.strip():
        return None
    requested = _normalize_app_name(application_name)
    aliases = {
        "chrome": "google chrome",
        "google chrome": "google chrome",
        "notepad": "notepad",
        "edge": "microsoft edge",
        "vscode": "visual studio code",
        "vs code": "visual studio code",
    }
    names = {requested, aliases.get(requested, requested)}
    matches = []
    for root in _start_menu_roots():
        try:
            for shortcut in root.rglob("*.lnk"):
                if shortcut.is_file() and _normalize_app_name(shortcut.stem) in names:
                    matches.append(shortcut)
        except OSError:
            continue
    exact = [p for p in matches if _normalize_app_name(p.stem) == requested]
    choices = exact or matches
    # Duplicate shortcuts in different Start Menu folders have the same name.
    if len({_normalize_app_name(p.stem) for p in choices}) != 1:
        return None
    return sorted(choices, key=str)[0] if choices else None


def open_discovered_application(application_name: str) -> str:
    """Open an application only when its shortcut is found in the Start Menu."""

    shortcut = find_application_shortcut(application_name)

    if shortcut is None:
        return f"Could not find '{application_name}' in the Windows Start Menu."

    start_file = getattr(os, "startfile", None)
    if start_file is None:
        return "Opening Start Menu shortcuts is supported on Windows only."

    try:
        start_file(str(shortcut))
        return f"Opening {shortcut.stem}."
    except OSError as error:
        return f"Could not open {shortcut.stem}: {error}"
