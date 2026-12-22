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


def discover_registered_apps() -> list[dict]:
    """Read Windows Start's registered desktop and Store applications."""
    import json
    import subprocess
    if os.name != "nt":
        return []
    command = ("[Console]::OutputEncoding = [System.Text.Encoding]::UTF8; "
               "Get-StartApps | Select-Object Name,AppID | ConvertTo-Json -Compress")
    try:
        result = subprocess.run(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", command],
            capture_output=True, text=True, encoding="utf-8", timeout=15, check=True,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        entries = json.loads(result.stdout or "[]")
        if isinstance(entries, dict):
            entries = [entries]
        return [e for e in entries if isinstance(e, dict)
                and isinstance(e.get("Name"), str) and isinstance(e.get("AppID"), str)]
    except (OSError, ValueError, subprocess.SubprocessError):
        return []



def discover_all_applications() -> list[str]:
    """Combine Start Menu shortcuts with Windows-registered applications.

    Windows' Get-StartApps registry includes many packaged applications that
    do not expose a normal .lnk shortcut. Names are deduplicated case-insensitively.
    """
    applications = {
        name.casefold(): name.strip()
        for name in discover_applications()
        if isinstance(name, str) and name.strip()
    }
    for entry in discover_registered_apps():
        name = entry.get("Name")
        if isinstance(name, str) and name.strip():
            applications.setdefault(name.strip().casefold(), name.strip())
    return sorted(applications.values(), key=str.casefold)


def find_registered_app(name: str, entries=None):
    """Find an exact registered name; do not guess between different apps."""
    requested = _normalize_app_name(name)
    entries = discover_registered_apps() if entries is None else entries
    matches = {e["AppID"] for e in entries
               if _normalize_app_name(e["Name"]) == requested and e["AppID"]}
    return next(iter(matches)) if len(matches) == 1 else None


def open_registered_application(name: str) -> str | None:
    """Launch a registered app by its Windows-provided AppID."""
    import subprocess
    app_id = find_registered_app(name)
    if not app_id:
        return None
    try:
        subprocess.Popen(["explorer.exe", "shell:AppsFolder\\" + app_id])
        return f"Opening {name}."
    except OSError as error:
        return f"Could not open {name}: {error}"
