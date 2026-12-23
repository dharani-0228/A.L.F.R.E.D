"""Close a matching Windows application or window gracefully.

The resolver uses visible top-level window titles and asks for clarification
when more than one window matches. It never force-terminates processes.
"""

from __future__ import annotations


class WindowCloseError(Exception):
    """Raised when a target cannot be resolved or closed safely."""


_ALIASES = {
    "chrome": ("google chrome",),
    "google chrome": ("google chrome",),
    "edge": ("microsoft edge",),
    "vscode": ("visual studio code",),
    "vs code": ("visual studio code",),
    "file explorer": ("file explorer",),
    "explorer": ("file explorer",),
}


def _desktop():
    try:
        from pywinauto import Desktop
    except ImportError as error:
        raise WindowCloseError(
            "Window closing requires desktop support. Install requirements-desktop.txt."
        ) from error
    try:
        return Desktop(backend="uia")
    except Exception as error:
        raise WindowCloseError(f"Could not access Windows windows: {error}") from error


def _title(window: object) -> str:
    try:
        return str(window.window_text() or "").strip()
    except Exception:
        try:
            return str(window.element_info.name or "").strip()
        except Exception:
            return ""


def close_target(name: str) -> str:
    """Close one matching visible window using its normal close request."""
    import re

    if not isinstance(name, str) or not name.strip():
        return "Please specify the application, file, folder, or window to close."

    target = re.sub(
        r"^(?:the|my)\s+", "", name.strip(), flags=re.IGNORECASE
    )
    target = re.sub(
        r"^(?:file|folder|app|application|window|website|site|tab)\s+",
        "",
        target,
        flags=re.IGNORECASE,
    )
    target = re.sub(
        r"\s+(?:app|application|window|folder|file|website|site|tab)$",
        "",
        target,
        flags=re.IGNORECASE,
    ).strip().casefold()
    if not target:
        return "Please specify the application, file, folder, or window to close."

    aliases = list(_ALIASES.get(target, (target,)))
    # Window captions usually show a document/folder name, not its full path.
    if "\\\\" in target or "/" in target:
        import ntpath
        leaf = ntpath.basename(target.rstrip("\\\\/"))
        if leaf:
            aliases.append(leaf)
            stem = ntpath.splitext(leaf)[0]
            if stem and stem.casefold() != leaf.casefold():
                aliases.append(stem)
    aliases = tuple(dict.fromkeys(alias.casefold() for alias in aliases))
    try:
        windows = _desktop().windows()
    except WindowCloseError:
        raise
    except Exception as error:
        raise WindowCloseError(f"Could not list open windows: {error}") from error

    visible = []
    for window in windows:
        title = _title(window)
        if not title:
            continue
        try:
            if window.is_visible() is False:
                continue
        except Exception:
            pass
        visible.append((window, title))

    exact = [
        item for item in visible
        if any(item[1].casefold() == alias for alias in aliases)
    ]
    matches = exact or [
        item for item in visible
        if any(alias in item[1].casefold() for alias in aliases)
    ]

    # De-duplicate multiple UI Automation wrappers for the same native window.
    unique = {}
    for window, title in matches:
        try:
            key = (int(window.process_id()), title.casefold())
        except Exception:
            key = title.casefold()
        unique.setdefault(key, (window, title))
    matches = list(unique.values())

    if not matches:
        return f"I couldn't find an open window matching '{name}'."
    if len(matches) > 1:
        titles = sorted({title for _, title in matches}, key=str.casefold)
        return "More than one window matched. Specify one: " + "; ".join(titles)

    window, title = matches[0]
    try:
        title_lower = title.casefold()
        browser_markers = (
            "google chrome", "microsoft edge", "mozilla firefox",
            "brave", "opera",
        )
        is_browser_page = (
            any(marker in title_lower for marker in browser_markers)
            and target not in {"chrome", "google chrome", "edge", "microsoft edge",
                               "firefox", "brave", "opera", "browser"}
        )
        if is_browser_page:
            # Send Ctrl+W to the matched browser window to close its active tab,
            # rather than closing the entire browser window and its other tabs.
            window.type_keys("^w", set_foreground=True)
            return f"Asked the browser to close the tab matching '{name}'."
        window.close()
        return f"Asked Windows to close '{title}'."
    except Exception as error:
        raise WindowCloseError(f"Windows could not close '{title}': {error}") from error
