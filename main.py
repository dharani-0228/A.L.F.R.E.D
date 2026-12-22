from ai_engine.ai_router import ask_ai
from computer.app_discovery import discover_all_applications
from computer.file_access import FileAccessError, search_files, open_file, read_text_file
from computer.visual_detection import VisualDetectionError, find_template_on_screen
from memory.memory_suggestions import detect_memory_suggestion
from memory.memory_conflicts import find_memory_conflicts

from memory.long_term_memory import (
    MEMORY_CATEGORIES,
    save_memory,
    get_memories,
    delete_memory,
    replace_memory,
    get_memory_history
)


def main():
    # Start/reuse Ollama in the background without delaying the terminal UI.
    import threading
    from ai_engine.ollama_startup import warm_model
    threading.Thread(target=warm_model, daemon=True).start()

    current_mode = "auto"
    voice_enabled = False

    print("=" * 45)
    print("          ALFRED AI SYSTEM")
    print("=" * 45)

    print("ALFRED is online.")
    print("Local AI: NVIDIA Nemotron")
    print("Cloud AI: Groq")
    print(f"AI mode: {current_mode.upper()}")
    print("Commands: mode local | mode cloud | mode auto")
    print("Files: find file <name> | find folder <name> | read file <path> | open <name or path>")
    print("Screen: read screen | find text <phrase> | find icon <template image name>")
    print("Screen summary: understand screen | find target <name>")
    print("Apps: list apps")
    print("Windows: list windows | inspect active window | inspect window <title>")
    print("Memory: remember: <information>")
    print("Categorized: remember preference: <information>")
    print("Categories: preference, project, personal, instruction, general")
    print("View: memories | memories preference | memory history")
    print("Voice mode: type voice on to enable hands-free interaction.")
    print("Type 'mode' to check the current mode.")
    print("Type 'exit' to shut down.")

    while True:

        print()
        if voice_enabled:
            try:
                user_message = listen()
            except VoiceInputError as error:
                print(f"ALFRED: {error}")
                continue
        else:
            user_message = input("YOU: ").strip()

        if user_message.lower() == "exit":
            print("ALFRED: Goodbye!")
            break

        if not user_message:
            continue

        if user_message.lower() in ("voice on", "start voice", "enable voice"):
            try:
                from interface.voice_assistant import listen, speak, VoiceInputError
            except ImportError:
                print(
                    "ALFRED: Voice support is not installed. "
                    "Run: python -m pip install -r requirements-voice.txt"
                )
                continue

            voice_enabled = True
            print("ALFRED: Voice mode activated. Say voice off to return to keyboard mode.")
            try:
                speak("Voice mode activated. I am listening.")
            except RuntimeError as error:
                print(f"ALFRED: {error}")
            continue

        if user_message.lower() in ("voice off", "stop voice", "disable voice"):
            voice_enabled = False
            print("ALFRED: Voice mode deactivated. Keyboard mode restored.")
            continue

        if user_message.lower() in ("list apps", "list applications", "installed apps"):
            try:
                applications = discover_all_applications()
                if applications:
                    visible = applications[:100]
                    print(f"ALFRED: I found {len(applications)} installed application(s):")
                    for index, application in enumerate(visible, start=1):
                        print(f"{index}. {application}")
                    if len(applications) > len(visible):
                        print(f"...and {len(applications) - len(visible)} more application(s).")
                    if voice_enabled:
                        speak(f"I found {len(applications)} applications. Their names are displayed on screen.")
                else:
                    print("ALFRED: I couldn't find any Start Menu or registered applications.")
            except Exception as error:
                print(f"ALFRED: Application discovery failed: {error}")
            continue


        # Find a known icon visually; this reports a location but never clicks.
        if user_message.lower() == "find icon" or user_message.lower().startswith("find icon "):
            template_name = user_message[len("find icon"):].strip().strip('"')
            if not template_name:
                print("ALFRED: Tell me the exact name of the icon reference image.")
                continue
            try:
                result = find_template_on_screen(template_name)
                if result["found"]:
                    center = result["center"]
                    print(
                        "ALFRED: I found a visual match for "
                        f"{result['template']} at ({center['x']}, {center['y']}) "
                        f"with confidence {result['confidence']:.0%}."
                    )
                else:
                    print(
                        "ALFRED: I couldn't find a reliable match for "
                        f"{result['template']}. Best confidence: "
                        f"{result['confidence']:.0%}."
                    )
            except VisualDetectionError as error:
                print(f"ALFRED: {error}")
            continue

        # Identify a named screen target without activating it.
        if user_message.lower().startswith("find target "):
            from computer.screen_targets import identify_targets
            from computer.screen_understanding import understand_screen
            query = user_message[len("find target "):].strip().strip('"')
            try:
                result = identify_targets(understand_screen(), query)
                if not result["candidates"]:
                    print("ALFRED: No matching target found.")
                else:
                    for item in result["candidates"]:
                        pos = item["bounds"]
                        location = f" at ({pos['center_x']}, {pos['center_y']})" if pos else ""
                        print(f"ALFRED: {item['name']} [{item['source']}, {item['type'] or 'text'}]{location}")
                    if result["ambiguous"]:
                        print("ALFRED: Multiple equally ranked matches; please specify which one.")
                print("ALFRED: Read-only results; no control was activated.")
            except Exception as error:
                print(f"ALFRED: Could not identify target: {error}")
            continue

        # Build one local, read-only report from OCR, UI Automation and known icons.
        if user_message.lower() == "understand screen":
            try:
                from computer.screen_understanding import understand_screen
                report = understand_screen()
                print("ALFRED: Local screen understanding report")
                ocr = report["ocr"]
                print(f"OCR: {ocr['status']} ({ocr.get('word_count', 0)} words, {ocr.get('line_count', 0)} lines)")
                if ocr.get("error"):
                    print(f"  {ocr['error']}")
                for line in ocr.get("lines", []):
                    print(f"  ({line['left']}, {line['top']}) [{line['confidence']:.0f}%] {line['text']}")
                if ocr.get("truncated"):
                    print("  Additional OCR lines were omitted from this report.")

                window = report["window"]
                print(f"Active window: {window['status']} — {window.get('window') or 'unknown'}")
                if window.get("error"):
                    print(f"  {window['error']}")
                for control in window.get("controls", []):
                    bounds = control.get("bounds")
                    position = f" at ({bounds['center_x']}, {bounds['center_y']})" if bounds else ""
                    name = control.get("name") or "(unnamed)"
                    print(f"  {control['control_type']}: {name} | enabled={control['enabled']}{position}")
                if window.get("truncated"):
                    print("  Additional UI controls were omitted from this report.")

                icons = report["icons"]
                print(f"Known icons: {icons['status']} ({icons.get('templates_checked', 0)} template(s) checked)")
                for match in icons.get("matches", []):
                    center = match["center"]
                    print(f"  {match['template']} at ({center['x']}, {center['y']}) [{match['confidence']:.0%}]")
                for error in icons.get("errors", []):
                    print(f"  {error}")
                if icons.get("error"):
                    print(f"  {icons['error']}")
                print("ALFRED: This report is local and read-only. No controls were activated.")
            except Exception as error:
                print(f"ALFRED: Screen understanding failed: {type(error).__name__}: {error}")
            continue

        # Read screen text locally with OCR; screenshots remain in memory.
        if user_message.lower() == "read screen":
            try:
                from computer.screen_vision import read_screen_layout, ScreenVisionError
                layout = read_screen_layout()
                if not layout["lines"]:
                    print("ALFRED: I couldn't detect readable text on the screen.")
                else:
                    print(f"ALFRED: I read {layout['word_count']} word(s) across {layout['line_count']} line(s):")
                    for line in layout["lines"][:60]:
                        print(
                            f"({line['left']}, {line['top']}) "
                            f"[{line['confidence']:.0f}%] {line['text']}"
                        )
                    if layout["line_count"] > 60:
                        print(f"...and {layout['line_count'] - 60} more line(s).")
            except ImportError:
                print("ALFRED: OCR support is not installed. Install requirements-desktop.txt.")
            except Exception as error:
                print(f"ALFRED: Screen reading failed: {error}")
            continue

        if user_message.lower() == "find text" or user_message.lower().startswith("find text "):
            phrase = user_message[len("find text"):].strip()
            if not phrase:
                print("ALFRED: Tell me which text to find.")
                continue
            try:
                from computer.screen_vision import find_text_on_screen, ScreenVisionError
                matches = find_text_on_screen(phrase)
                if matches:
                    print(f"ALFRED: I found {len(matches)} matching line(s):")
                    for line in matches:
                        print(
                            f"({line['left']}, {line['top']}) "
                            f"{line['width']}x{line['height']}: {line['text']}"
                        )
                else:
                    print(f"ALFRED: I couldn't find '{phrase}' on the screen.")
            except ImportError:
                print("ALFRED: OCR support is not installed. Install requirements-desktop.txt.")
            except Exception as error:
                print(f"ALFRED: Text search failed: {error}")
            continue

        if user_message.lower() == "list windows":
            try:
                from computer.ui_inspection import list_windows
                windows = list_windows()
                if not windows:
                    print("ALFRED: I couldn't find any titled visible windows.")
                else:
                    print(f"ALFRED: I found {len(windows)} visible window(s):")
                    for window in windows:
                        bounds = window.get("bounds")
                        position = ""
                        if bounds:
                            position = (
                                f" ({bounds['left']}, {bounds['top']}) "
                                f"{bounds['right'] - bounds['left']}x"
                                f"{bounds['bottom'] - bounds['top']}"
                            )
                        print(f"- {window['title']}{position}")
            except ImportError:
                print("ALFRED: UI inspection support is not installed. Install requirements-desktop.txt.")
            except Exception as error:
                print(f"ALFRED: Window listing failed: {error}")
            continue

        if user_message.lower() in ("inspect active window", "inspect window") or user_message.lower().startswith("inspect window "):
            command = user_message.strip()
            if command.lower() == "inspect window":
                print("ALFRED: Tell me the exact window title, or use 'inspect active window'.")
                continue
            title = None
            if command.lower().startswith("inspect window "):
                title = command[len("inspect window "):].strip().strip('"')
                if not title:
                    print("ALFRED: Tell me the window title to inspect.")
                    continue
            try:
                from computer.ui_inspection import inspect_window
                result = inspect_window(title)
                print(
                    f"ALFRED: {result['window']} exposes "
                    f"{result['control_count']} visible control(s):"
                )
                for control in result["controls"]:
                    bounds = control.get("bounds")
                    position = ""
                    if bounds:
                        position = f" at ({bounds['center_x']}, {bounds['center_y']})"
                    name = control["name"] or "(unnamed)"
                    print(
                        f"- {control['control_type']}: {name}"
                        f" | enabled={control['enabled']}{position}"
                    )
                if result["truncated"]:
                    print("ALFRED: Output limited to the first 150 controls.")
            except ImportError:
                print("ALFRED: UI inspection support is not installed. Install requirements-desktop.txt.")
            except Exception as error:
                print(f"ALFRED: Window inspection failed: {error}")
            continue

        # Read-only file search, reading, and opening.
        lowered_message = user_message.lower()
        if (
            lowered_message in ("find file", "search file", "search files")
            or lowered_message.startswith(("find file ", "search file ", "search files "))
        ):
            command_words = user_message.split(maxsplit=2)
            query = command_words[2].strip() if len(command_words) == 3 else ""
            if not query:
                print("ALFRED: Please provide part of a file name, e.g. 'find file notes'.")
                continue
            try:
                matches = search_files(query, max_results=20)
                if matches:
                    print(f"ALFRED: I found {len(matches)} matching file(s):")
                    for index, match in enumerate(matches, start=1):
                        print(f"{index}. {match}")
                    if voice_enabled:
                        speak(f"I found {len(matches)} matching files. The paths are displayed on screen.")
                else:
                    print("ALFRED: I couldn't find matching files in the searched locations.")
                    if voice_enabled:
                        speak("I couldn't find any matching files.")
            except FileAccessError as error:
                print(f"ALFRED: {error}")
            continue

        if lowered_message == "find folder" or lowered_message.startswith("find folder "):
            from computer.item_discovery import find_items
            query = user_message[len("find folder"):].strip().strip('"')
            if not query:
                print("ALFRED: Provide part of a folder name.")
                continue
            matches = find_items(query, kind="folder", partial=True)
            if matches:
                for index, match in enumerate(matches, start=1):
                    print(f"{index}. {match}")
                print("ALFRED: Use the full path with 'open folder' to open one.")
            else:
                print("ALFRED: No matching folder found in the searched locations.")
            continue

        if lowered_message == "read file" or lowered_message.startswith("read file "):
            path = user_message[len("read file"):].strip().strip('"')
            if not path:
                print("ALFRED: Provide the full path of the text file to read.")
                continue
            try:
                file_content = read_text_file(path)
                print("\nALFRED: File contents:\n")
                print(file_content)
            except FileAccessError as error:
                print(f"ALFRED: {error}")
            continue

        # Resolve apps, known folders and websites before conversational AI.
        command_parts = user_message.strip().split(maxsplit=1)
        if len(command_parts) == 2 and command_parts[0].lower() in ("open", "launch", "start"):
            from computer.launch_targets import open_target
            result = open_target(command_parts[1])
            print("ALFRED:", result)
            if voice_enabled:
                try:
                    speak(result)
                except RuntimeError as error:
                    print(f"ALFRED: {error}")
            continue

        # Change or display the AI mode.
        if user_message.lower() == "mode":
            print(f"ALFRED: Current AI mode is {current_mode.upper()}.")
            continue

        if user_message.lower().startswith("mode "):
            requested_mode = user_message.lower().split()

            if len(requested_mode) != 2 or requested_mode[1] not in ("local", "cloud", "auto"):
                print("ALFRED: Use 'mode local', 'mode cloud', or 'mode auto'.")
                continue

            current_mode = requested_mode[1]

            if current_mode == "local":
                print("ALFRED: Local mode activated. NVIDIA Nemotron will handle your requests.")
            elif current_mode == "cloud":
                print("ALFRED: Cloud mode activated. Groq will handle your requests.")
                print("ALFRED: Avoid sending passwords, API keys, or other sensitive information in cloud mode.")
            else:
                print("ALFRED: Automatic mode activated. I will select the AI for each request.")

            continue

        # Save either a general memory or a memory with a category.
        if user_message.lower().startswith("remember "):
            command = user_message[9:]
            category, separator, information = command.partition(":")

            if not separator:
                print("ALFRED: Use 'remember category: information'.")
                continue

            category = category.strip().lower()
            information = information.strip()

            if category not in MEMORY_CATEGORIES:
                print("ALFRED: Choose one of these categories:", ", ".join(MEMORY_CATEGORIES))
            elif not information:
                print("ALFRED: Please provide information to remember.")
            else:
                print("ALFRED:", save_memory(information, category=category))

            continue

        if user_message.lower().startswith("remember:"):

            information = user_message[9:].strip()

            if information:
                print("ALFRED:", save_memory(information))
            else:
                print("ALFRED: Please provide information to remember.")

            continue

        # Show previous versions that were archived during replacement.
        if user_message.lower() == "memory history":
            history = get_memory_history()

            if not history:
                print("ALFRED: No archived memory versions found.")
            else:
                print("ALFRED: Archived memory versions:")
                for record in history:
                    print(
                        f"Memory ID: {record[0]} | Category: {record[2]} | "
                        f"Archived: {record[3]} | Previous text: {record[1]}"
                    )

            continue

        # Show all memories or only one category.
        if user_message.lower() == "memories" or user_message.lower().startswith("memories "):

            parts = user_message.lower().split()
            category = parts[1] if len(parts) == 2 else None

            if len(parts) > 2 or (category and category not in MEMORY_CATEGORIES):
                print("ALFRED: Use 'memories' or 'memories category'.")
                continue

            records = get_memories(category=category)

            if not records:
                print("ALFRED: No saved memories found.")
            else:
                print("ALFRED: Your saved memories:")
                for record in records:
                    print(
                        f"ID: {record[0]} | Category: {record[3]} | "
                        f"{record[1]}"
                    )

            continue

        if user_message.lower().startswith("forget:"):

            memory_id = user_message[7:].strip()

            try:
                deleted = delete_memory(int(memory_id))

                if deleted:
                    print("ALFRED: Memory deleted successfully.")
                else:
                    print("ALFRED: Memory ID not found.")

            except ValueError:
                print("ALFRED: Please provide a valid memory ID.")

            continue

        print("\nALFRED: Thinking...")
        response_route = ["local"]

        from computer.screen_context import (
            is_screen_related_request,
            build_screen_context_prompt,
        )
        if is_screen_related_request(user_message):
            if current_mode == "cloud":
                response = (
                    "I keep screen content local for privacy. Switch to Auto or Local "
                    "mode before asking me about the current page or application."
                )
            else:
                try:
                    from computer.screen_understanding import understand_screen
                    screen_report = understand_screen()
                    contextual_message = build_screen_context_prompt(
                        user_message, screen_report
                    )
                    response = ask_ai(contextual_message, model="local", on_route=lambda route: response_route.__setitem__(0, route))
                except Exception as error:
                    response = (
                        "I couldn't inspect the current screen locally: "
                        f"{type(error).__name__}: {error}"
                    )
        else:
            response = ask_ai(user_message, model=current_mode, on_route=lambda route: response_route.__setitem__(0, route))

        print(f"\nALFRED({response_route[0]}):", response)
        if voice_enabled:
            try:
                speak(response)
            except RuntimeError as error:
                print(f"ALFRED: {error}")

        # Suggest useful memories only after normal conversation turns.
        # The detector never saves anything; explicit approval is required.
        suggestion = detect_memory_suggestion(user_message)

        if suggestion:
            print(
                "\nALFRED: This may be useful to remember:"
                f" {suggestion['information']}"
            )
            print(f"ALFRED: Suggested category: {suggestion['category']}")

            while True:
                approval = input(
                    "ALFRED: Would you like me to save this? (yes/no): "
                ).strip().lower()

                if approval in ("yes", "y"):
                    conflicts = find_memory_conflicts(
                        suggestion["information"],
                        suggestion["category"]
                    )

                    if not conflicts:
                        print(
                            "ALFRED:",
                            save_memory(
                                suggestion["information"],
                                category=suggestion["category"]
                            )
                        )
                        break

                    print("ALFRED: I found memories that may conflict:")
                    for record in conflicts:
                        print(
                            f"ID: {record[0]} | Existing: {record[1]}"
                        )
                    print(
                        "ALFRED: Choose 'replace ID' to archive and replace "
                        "one, 'keep' to save both, or 'no' to discard the new memory."
                    )

                    while True:
                        decision = input("ALFRED: Your choice: ").strip().lower()

                        if decision == "keep":
                            print(
                                "ALFRED:",
                                save_memory(
                                    suggestion["information"],
                                    category=suggestion["category"]
                                )
                            )
                            break

                        if decision == "no":
                            print("ALFRED: I won't save the new memory.")
                            break

                        if decision.startswith("replace "):
                            try:
                                selected_id = int(decision.split(maxsplit=1)[1])
                            except ValueError:
                                print("ALFRED: Use 'replace' followed by a memory ID.")
                                continue

                            if selected_id not in {record[0] for record in conflicts}:
                                print("ALFRED: Choose an ID from the conflict list.")
                                continue

                            if replace_memory(selected_id, suggestion["information"]):
                                print(
                                    "ALFRED: Memory replaced. The previous version "
                                    "has been archived."
                                )
                            else:
                                print("ALFRED: I couldn't replace that memory.")
                            break

                        print("ALFRED: Choose 'replace ID', 'keep', or 'no'.")

                    break

                if approval in ("no", "n"):
                    print("ALFRED: Understood. I won't save it.")
                    break

                print("ALFRED: Please answer yes or no.")


if __name__ == "__main__":
    main()
