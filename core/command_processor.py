"""Shared command handling for ALFRED's terminal and future interface adapters.

This module contains no terminal printing or graphical-widget calls. Entry
points translate the same structured result into their own presentation.
"""
from __future__ import annotations

import importlib
import logging
from dataclasses import dataclass
from typing import Any, Mapping


@dataclass(frozen=True)
class CommandResult:
    """The result of a recognised command.

    The action tells the interface about state changes it owns (mode, voice,
    or application shutdown). Ordinary commands use the default reply action.
    """

    text: str
    action: str = "reply"
    value: str | None = None


def format_memory_records(records) -> str:
    """Format saved memories consistently in both interfaces."""
    if not records:
        return "Your local memory is currently empty."

    lines = ["YOUR SAVED MEMORIES"]
    for record in records:
        memory_id, information, _created_at, category = record
        lines.append(f"#{memory_id} · {category.upper()}\n{information}")
    return "\n\n".join(lines)


def _service(services: Mapping[str, Any] | None, name: str, module: str, attribute: str):
    """Resolve an optional test seam or import a feature only when needed."""
    if services and name in services:
        return services[name]
    return getattr(importlib.import_module(module), attribute)


def _failure(operation: str, error: Exception) -> CommandResult:
    logging.getLogger(__name__).exception("%s command failed", operation)
    return CommandResult(
        f"{operation} failed ({type(error).__name__}). Check logs/alfred.log for details."
    )


def _handle_command_impl(
    message: str,
    current_mode: str = "auto",
    *,
    services: Mapping[str, Any] | None = None,
) -> CommandResult | None:
    """Handle a built-in ALFRED command, or return None for normal chat.

    The function is used by main.py and can be reused by future interface
    adapters. It performs the requested feature but never prints, reads
    terminal input, or touches graphical widgets. The caller applies any
    returned state action on its own thread.
    """
    if not isinstance(message, str) or not message.strip():
        return None

    original = message.strip()
    # One canonical command path for keyboard input and speech transcripts.
    # Speech recognition may retain wake words, politeness and punctuation.
    import re
    spoken_command = re.match(
        r"^(?:hey\s+alfred[,\s]+)?"
        r"(?:(?:please|can you|could you|would you|i want you to)\s+)*"
        r"(open|launch|start|close|quit|shut down)(?:\s+up)?(?:\s+(.*))?$",
        original,
        flags=re.IGNORECASE,
    )
    if spoken_command:
        verb = spoken_command.group(1)
        target = (spoken_command.group(2) or "").strip()
        target = target.rstrip(".,!?;:").strip()
        target = re.sub(
            r"(?:\s+for me|\s+please|\s+thanks|\s+thank you)+$",
            "",
            target,
            flags=re.IGNORECASE,
        ).strip()
        target = target.rstrip(".,!?;:").strip()
        if target.casefold() in {"please", "thanks", "thank you", "for me"}:
            target = ""
        target = re.sub(r"^(?:the|my)\s+", "", target, flags=re.IGNORECASE)
        target = re.sub(
            r"\s+(?:app|application)$", "", target, flags=re.IGNORECASE
        )
        original = f"{verb} {target}".strip()
    lowered = original.casefold()

    if lowered == "exit":
        return CommandResult("Goodbye!", action="exit")

    if lowered in ("voice on", "start voice", "enable voice", "voice mode", "start voice mode", "enable voice mode"):
        return CommandResult("Voice mode activated.", action="voice_on")

    if lowered in ("voice off", "stop voice", "disable voice", "stop voice mode", "disable voice mode", "keyboard mode"):
        return CommandResult("Voice mode deactivated.", action="voice_off")

    if lowered in ("mode", "show mode"):
        return CommandResult(f"Current AI mode: {current_mode.upper()}.")

    if lowered.startswith("mode "):
        parts = lowered.split()
        if len(parts) != 2 or parts[1] not in ("auto", "local", "cloud"):
            return CommandResult("Choose one AI mode: auto, local, or cloud.")
        return CommandResult(f"{parts[1].upper()} mode selected.", action="mode", value=parts[1])

    if lowered in ("help", "commands"):
        return CommandResult(
            "AI modes: mode auto | mode local | mode cloud\n"
            "Voice: voice on | voice off\n"
            "Apps and websites: list apps | open <name or website> | close <app, file, folder, or window>\n"
            "Files: find file <name> | find folder <name> | read file <path> | open file <path>\n"
            "Screen: understand screen | read screen | find text <phrase> | find target <name> | find icon <image>\n"
            "Windows: list windows | inspect active window | inspect window <title>\n"
            "Memory: remember: <text> | remember <category>: <text> | memories [category] | "
            "memory history | forget: <id> | confirm forget: <id> | cancel forget\n"
            "Type exit to close ALFRED."
        )

    if lowered in ("list apps", "list applications", "installed apps"):
        try:
            discover = _service(services, "discover_all_applications", "computer.app_discovery", "discover_all_applications")
            applications = discover()
            if not applications:
                return CommandResult("No Start Menu or Windows-registered applications were found.")
            shown = applications[:100]
            lines = [f"I found {len(applications)} installed application(s):"]
            lines.extend(f"{index}. {name}" for index, name in enumerate(shown, start=1))
            if len(applications) > len(shown):
                lines.append(f"...and {len(applications) - len(shown)} more application(s).")
            return CommandResult("\n".join(lines))
        except Exception as error:
            return _failure("Application discovery", error)

    if lowered == "understand screen":
        try:
            understand = _service(services, "understand_screen", "computer.screen_understanding", "understand_screen")
            explain = _service(services, "explain_screen", "computer.screen_explanation", "explain_screen")
            return CommandResult(explain(understand()))
        except ImportError:
            return CommandResult("Screen understanding support is not installed. Install requirements-desktop.txt.")
        except Exception as error:
            return _failure("Screen understanding", error)

    if lowered == "read screen":
        try:
            read_layout = _service(services, "read_screen_layout", "computer.screen_vision", "read_screen_layout")
            layout = read_layout()
            lines = layout.get("lines", [])
            if not lines:
                return CommandResult("I couldn't detect readable text on the screen.")
            visible = [
                f"({line['left']}, {line['top']}) {line['text']}"
                for line in lines[:60]
            ]
            if len(lines) > 60:
                visible.append(f"...and {len(lines) - 60} more line(s).")
            return CommandResult("\n".join(visible))
        except ImportError:
            return CommandResult("OCR support is not installed. Install requirements-desktop.txt.")
        except Exception as error:
            return _failure("Screen reading", error)

    if lowered == "find text" or lowered.startswith("find text "):
        phrase = original[len("find text"):].strip()
        if not phrase:
            return CommandResult("Tell me which text to find.")
        try:
            find_text = _service(services, "find_text_on_screen", "computer.screen_vision", "find_text_on_screen")
            matches = find_text(phrase)
            if not matches:
                return CommandResult(f"I couldn't find '{phrase}' on the screen.")
            return CommandResult("\n".join(
                f"({line['left']}, {line['top']}) {line.get('width', 0)}x{line.get('height', 0)}: {line['text']}"
                for line in matches
            ))
        except ImportError:
            return CommandResult("OCR support is not installed. Install requirements-desktop.txt.")
        except Exception as error:
            return _failure("Text search", error)

    if lowered == "find target" or lowered.startswith("find target "):
        query = original[len("find target"):].strip().strip('"')
        if not query:
            return CommandResult("Enter the name of the visible screen target to find.")
        try:
            understand = _service(services, "understand_screen", "computer.screen_understanding", "understand_screen")
            identify = _service(services, "identify_targets", "computer.screen_targets", "identify_targets")
            result = identify(understand(), query)
            candidates = result.get("candidates", [])
            if not candidates:
                return CommandResult(f"I couldn't find '{query}' on the current screen.")
            lines = []
            for item in candidates:
                bounds = item.get("bounds")
                position = f" at ({bounds['center_x']}, {bounds['center_y']})" if bounds else ""
                lines.append(f"• {item['name']} [{item['source']}, {item.get('type') or 'text'}]{position}")
            if result.get("ambiguous"):
                lines.append("Multiple equally ranked matches were found; please be more specific.")
            lines.append("Read-only identification; no control was activated.")
            return CommandResult("\n".join(lines))
        except ImportError:
            return CommandResult("Screen understanding support is not installed. Install requirements-desktop.txt.")
        except Exception as error:
            return _failure("Screen target identification", error)

    if lowered == "list windows":
        try:
            list_windows = _service(services, "list_windows", "computer.ui_inspection", "list_windows")
            windows = list_windows()
            if not windows:
                return CommandResult("No titled visible windows were found.")
            lines = []
            for item in windows:
                bounds = item.get("bounds")
                position = ""
                if bounds:
                    position = (
                        f" ({bounds['left']}, {bounds['top']}) "
                        f"{bounds['right'] - bounds['left']}x"
                        f"{bounds['bottom'] - bounds['top']}"
                    )
                lines.append(f"• {item['title']}{position}")
            return CommandResult("\n".join(lines))
        except ImportError:
            return CommandResult("UI inspection support is not installed. Install requirements-desktop.txt.")
        except Exception as error:
            return _failure("Window listing", error)

    if lowered == "inspect window":
        return CommandResult("Tell me the exact window title, or use 'inspect active window'.")

    if lowered == "inspect active window" or lowered.startswith("inspect window "):
        title = None
        if lowered.startswith("inspect window "):
            title = original[len("inspect window "):].strip().strip('"')
            if not title:
                return CommandResult("Tell me the window title to inspect.")
        try:
            inspect = _service(services, "inspect_window", "computer.ui_inspection", "inspect_window")
            result = inspect(title)
            lines = [
                f"{result['window']} exposes {result['control_count']} visible control(s):"
            ]
            for control in result.get("controls", []):
                bounds = control.get("bounds")
                position = f" at ({bounds['center_x']}, {bounds['center_y']})" if bounds else ""
                name = control.get("name") or "(unnamed)"
                lines.append(
                    f"• {control['control_type']}: {name} | "
                    f"enabled={control['enabled']}{position}"
                )
            if result.get("truncated"):
                lines.append("Output limited to the first 150 controls.")
            return CommandResult("\n".join(lines))
        except ImportError:
            return CommandResult("UI inspection support is not installed. Install requirements-desktop.txt.")
        except Exception as error:
            return _failure("Window inspection", error)

    if (
        lowered in ("find file", "search file", "search files")
        or lowered.startswith(("find file ", "search file ", "search files "))
    ):
        parts = original.split(maxsplit=2)
        query = parts[2].strip() if len(parts) == 3 else ""
        if not query:
            return CommandResult("Please provide part of a file name, e.g. 'find file notes'.")
        try:
            search = _service(services, "search_files", "computer.file_access", "search_files")
            matches = search(query, max_results=20)
            if not matches:
                return CommandResult("I couldn't find matching files in the searched locations.")
            return CommandResult("\n".join(
                f"{index}. {path}" for index, path in enumerate(matches, start=1)
            ))
        except Exception as error:
            if type(error).__name__ == "FileAccessError":
                return CommandResult(str(error))
            return _failure("File search", error)

    if lowered == "find folder" or lowered.startswith("find folder "):
        query = original[len("find folder"):].strip().strip('"')
        if not query:
            return CommandResult("Provide part of a folder name.")
        try:
            find_items = _service(services, "find_items", "computer.item_discovery", "find_items")
            matches = find_items(query, kind="folder", partial=True)
            if not matches:
                return CommandResult("No matching folder found in the searched locations.")
            return CommandResult("\n".join(
                f"{index}. {path}" for index, path in enumerate(matches, start=1)
            ) + "\nUse the full path with 'open folder' to open one.")
        except Exception as error:
            return _failure("Folder search", error)

    if lowered == "read file" or lowered.startswith("read file "):
        path = original[len("read file"):].strip().strip('"')
        if not path:
            return CommandResult("Provide the full path of the text file to read.")
        try:
            read_file = _service(services, "read_text_file", "computer.file_access", "read_text_file")
            return CommandResult(read_file(path))
        except Exception as error:
            if type(error).__name__ == "FileAccessError":
                return CommandResult(str(error))
            return _failure("File reading", error)

    if lowered == "open file" or lowered.startswith("open file "):
        path = original[len("open file"):].strip().strip('"')
        if not path:
            return CommandResult("Provide the full path of the file to open.")
        try:
            open_file = _service(services, "open_file", "computer.file_access", "open_file")
            return CommandResult(open_file(path))
        except Exception as error:
            if type(error).__name__ == "FileAccessError":
                return CommandResult(str(error))
            return _failure("File opening", error)

    if lowered in ("close", "quit", "shut down"):
        return CommandResult(
            "Please specify the application, file, folder, or window to close."
        )

    if lowered.startswith(("close ", "quit ", "shut down ")):
        target = (
            original[len("shut down"):].strip()
            if lowered.startswith("shut down ")
            else original.split(maxsplit=1)[1].strip()
        )
        if target:
            try:
                close_target = _service(
                    services, "close_target", "computer.close_targets", "close_target"
                )
                return CommandResult(close_target(target))
            except Exception as error:
                return _failure("Window closing", error)

    if lowered in ("open", "launch", "start"):
        return CommandResult("Please specify an application, website, or folder name to open.")

    if lowered.startswith(("open ", "launch ", "start ")):
        target = original.split(maxsplit=1)[1].strip()
        if target:
            try:
                open_target = _service(services, "open_target", "computer.launch_targets", "open_target")
                return CommandResult(open_target(target))
            except Exception as error:
                return _failure("Target launch", error)

    if lowered in ("memories", "my memories") or lowered.startswith("memories "):
        from memory.long_term_memory import MEMORY_CATEGORIES, get_memories
        category = None
        if lowered.startswith("memories "):
            category = lowered.split(maxsplit=1)[1].strip()
            if category not in MEMORY_CATEGORIES:
                return CommandResult(
                    "Unknown memory category. Available: " + ", ".join(MEMORY_CATEGORIES)
                )
        return CommandResult(format_memory_records(get_memories(category=category)))

    if lowered.startswith("remember:"):
        from memory.long_term_memory import save_memory
        information = original[len("remember:"):].strip()
        return CommandResult(
            save_memory(information) if information else "Please provide information to remember."
        )

    if lowered.startswith("remember "):
        from memory.long_term_memory import MEMORY_CATEGORIES, save_memory
        category, separator, information = original[len("remember "):].partition(":")
        if not separator:
            return CommandResult("Use 'remember category: information'.")
        category = category.strip().casefold()
        information = information.strip()
        if category not in MEMORY_CATEGORIES:
            return CommandResult("Choose one of these categories: " + ", ".join(MEMORY_CATEGORIES))
        if not information:
            return CommandResult("Please provide information to remember.")
        return CommandResult(save_memory(information, category=category))

    if lowered in {"cancel forget", "cancel memory deletion"}:
        return CommandResult("Memory deletion cancelled. No saved memory was changed.")

    if lowered.startswith("confirm forget:"):
        from memory.long_term_memory import delete_memory
        memory_id = original[len("confirm forget:"):].strip()
        try:
            selected_id = int(memory_id)
        except ValueError:
            return CommandResult("Please provide a valid memory ID to confirm.")
        if selected_id <= 0:
            return CommandResult("Memory IDs must be positive whole numbers.")
        deleted = delete_memory(selected_id)
        return CommandResult(
            "Memory deleted successfully." if deleted else "Memory ID not found."
        )

    if lowered.startswith("forget:"):
        from memory.long_term_memory import get_memories
        memory_id = original[len("forget:"):].strip()
        try:
            selected_id = int(memory_id)
        except ValueError:
            return CommandResult("Please provide a valid memory ID.")
        if selected_id <= 0:
            return CommandResult("Memory IDs must be positive whole numbers.")
        if not any(record[0] == selected_id for record in get_memories()):
            return CommandResult("Memory ID not found.")
        return CommandResult(
            f"This will permanently delete memory #{selected_id}. "
            f"To confirm, enter 'confirm forget: {selected_id}'. "
            "To keep it, enter 'cancel forget'."
        )

    if lowered == "memory history":
        from memory.long_term_memory import get_memory_history
        history = get_memory_history()
        if not history:
            return CommandResult("No archived memory versions found.")
        return CommandResult("\n\n".join(
            f"Memory ID: {row[0]} | Category: {row[2]} | Archived: {row[3]}\nPrevious text: {row[1]}"
            for row in history
        ))

    if lowered == "find icon" or lowered.startswith("find icon "):
        template_name = original[len("find icon"):].strip().strip('"')
        if not template_name:
            return CommandResult("Tell me the exact name of the icon reference image.")
        try:
            find_template = _service(services, "find_template_on_screen", "computer.visual_detection", "find_template_on_screen")
            result = find_template(template_name)
            if result["found"]:
                center = result["center"]
                return CommandResult(
                    f"Found {result['template']} at ({center['x']}, {center['y']}) "
                    f"with {result['confidence']:.0%} confidence. I did not click it."
                )
            return CommandResult(
                f"I couldn't find a reliable match for {result['template']}. "
                f"Best confidence: {result['confidence']:.0%}."
            )
        except Exception as error:
            return _failure("Icon search", error)

    return None


def handle_command(
    message: str,
    current_mode: str = "auto",
    *,
    services: Mapping[str, Any] | None = None,
) -> CommandResult | None:
    """Safe public boundary: report unexpected command failures instead of crashing."""
    try:
        return _handle_command_impl(
            message, current_mode, services=services
        )
    except Exception as error:
        return _failure("Command processing", error)
