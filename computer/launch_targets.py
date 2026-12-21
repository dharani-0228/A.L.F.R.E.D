"""Resolve launch requests with desktop apps preferred over websites."""
import os
import subprocess
import webbrowser

from computer.app_discovery import (
    find_application_shortcut, open_discovered_application,
    open_registered_application,
)
from computer.web_sites import resolve_website

FOLDERS = {
    "pictures": "My Pictures", "picture": "My Pictures",
    "pictures folder": "My Pictures", "picture folder": "My Pictures",
    "downloads": "Downloads", "downloads folder": "Downloads",
    "documents": "Personal", "documents folder": "Personal",
    "desktop": "Desktop", "desktop folder": "Desktop",
    "music": "My Music", "music folder": "My Music",
    "videos": "My Video", "videos folder": "My Video",
}

def open_known_folder(name):
    """Use Windows known folders, including redirected locations."""
    folder = FOLDERS.get(name.casefold().strip())
    if not folder:
        return None
    if os.name != "nt":
        return "Known folders are supported on Windows only."
    if folder == "Downloads":
        # Windows Shell resolves the Downloads known folder.
        target = "shell:Downloads"
    else:
        target = "shell:" + folder
    try:
        subprocess.Popen(["explorer.exe", target])
        return f"Opening {name}."
    except OSError as error:
        return f"Could not open folder: {error}"

def open_target(name):
    """Explicit web requests go to browser; otherwise prefer installed apps."""
    name = name.strip()
    lower = name.casefold()
    if not name:
        return "Please specify an app, folder or website."
    explicit_web = any(lower.endswith(s) for s in
                       (" in web", " in browser", " in the browser"))
    if not explicit_web:
        folder_result = open_known_folder(name)
        if folder_result is not None:
            return folder_result
        if find_application_shortcut(name):
            return open_discovered_application(name)
        app_result = open_registered_application(name)
        if app_result is not None:
            return app_result
    url = resolve_website(name)
    if url:
        # Do not silently substitute a website for an app with the same name.
        if not explicit_web and "." not in lower:
            return (f"No installed app found for '{name}'. "
                    f"Use 'open {name} in web' for its website.")
        try:
            if webbrowser.open(url, new=2):
                return f"Opening {name} in your browser."
            return "Could not open the browser."
        except webbrowser.Error as error:
            return f"Could not open website: {error}"
    return (f"Could not find an app or folder named '{name}'. "
            "For a website, use its domain name.")
