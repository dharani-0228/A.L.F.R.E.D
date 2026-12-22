"""Resolve launch requests with desktop apps preferred over websites."""
import os
import subprocess
import webbrowser

from computer.app_discovery import (
    find_application_shortcut, open_discovered_application,
    open_registered_application,
)
from computer.web_sites import resolve_website, website_search_url
from computer.item_discovery import parse_item_request, find_items, open_item
from computer.file_access import FileAccessError
from pathlib import Path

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
    # Built-in known folders take priority over the generic "NAME folder"
    # parser, so "picture folder" keeps its traditional behaviour.
    if not explicit_web:
        folder_result = open_known_folder(name)
        if folder_result is not None:
            return folder_result
    kind, item_name = parse_item_request(name)
    # Explicit paths and named file/folder requests must not become web searches.
    if kind or Path(item_name).is_absolute():
        if kind and not explicit_web:
            folder_result = open_known_folder(item_name)
            if folder_result is not None:
                return folder_result
        try:
            if Path(item_name).exists():
                if kind == "folder" and not Path(item_name).is_dir():
                    return "That path is not a folder."
                if kind == "file" and not Path(item_name).is_file():
                    return "That path is not a file."
                return open_item(item_name)
            if Path(item_name).is_absolute():
                return "That path does not exist."
            matches = find_items(item_name, kind=kind)
            if not matches and item_name:
                matches = find_items(item_name, kind=kind, partial=True)
            if len(matches) == 1:
                return open_item(matches[0])
            if matches:
                return "Multiple matches; use the full path to open one:\n" + "\n".join(str(p) for p in matches)
            return f"No matching {kind or 'item'} found for '{item_name}'."
        except FileAccessError as error:
            return str(error)
    if not explicit_web:
        if find_application_shortcut(name):
            return open_discovered_application(name)
        app_result = open_registered_application(name)
        if app_result is not None:
            return app_result
    # Plain names may refer to a user file or folder, not an application.
    if not explicit_web:
        try:
            matches = find_items(name, include_drives=True)
            if len(matches) == 1:
                return open_item(matches[0])
            if matches:
                return "Multiple matches; use the full path to open one:\n" + "\n".join(str(p) for p in matches)
        except FileAccessError as error:
            return str(error)
    url = resolve_website(name)
    if not url and explicit_web:
        search_url = website_search_url(name)
        if not search_url:
            return "Please specify a website name."
        try:
            if webbrowser.open(search_url, new=2):
                return f"Searching the web for the official {name} website."
            return "Could not open the browser."
        except webbrowser.Error as error:
            return f"Could not open browser: {error}"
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
            "For a file or folder, use its full path or open file NAME / open folder NAME. For a website, use its domain name.")
