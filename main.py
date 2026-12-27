"""Terminal interface for ALFRED.

This module owns command-line input, output and optional voice prompts.
Command handling and AI response orchestration live in reusable core services.
"""
from __future__ import annotations

import logging

import core.storage  # noqa: F401  # Configure ALFRED-owned paths before other imports.

from ai_engine.ai_router import ask_ai
from ai_engine.ollama_startup import start_background_warmup
from computer.app_discovery import discover_all_applications
from computer.visual_detection import find_template_on_screen
from core.assistant_service import respond_to_message
from core.command_processor import handle_command
from core.logging_config import configure_logging
from memory.memory_conflicts import find_memory_conflicts
from memory.memory_suggestions import detect_memory_suggestion
from memory.long_term_memory import replace_memory, save_memory


def _command_services():
    """Keep small injectable seams for terminal tests and platform adapters."""
    return {
        "discover_all_applications": discover_all_applications,
        "find_template_on_screen": find_template_on_screen,
    }


def _offer_memory_suggestion(user_message: str) -> None:
    """Offer, but never automatically save, a suggested long-term memory."""
    suggestion = detect_memory_suggestion(user_message)
    if not suggestion:
        return

    print("\nALFRED: This may be useful to remember:", suggestion["information"])
    print("ALFRED: Suggested category:", suggestion["category"])

    while True:
        try:
            approval = input("ALFRED: Would you like me to save this? (yes/no): ").strip().lower()
        except (EOFError, KeyboardInterrupt):
            print("\nALFRED: Memory suggestion dismissed.")
            return

        if approval in ("yes", "y"):
            conflicts = find_memory_conflicts(
                suggestion["information"], suggestion["category"]
            )
            if not conflicts:
                print("ALFRED:", save_memory(
                    suggestion["information"], category=suggestion["category"]
                ))
                return

            print("ALFRED: I found memories that may conflict:")
            for record in conflicts:
                print(f"ID: {record[0]} | Existing: {record[1]}")
            print(
                "ALFRED: Choose 'replace ID' to archive and replace one, "
                "'keep' to save both, or 'no' to discard the new memory."
            )

            while True:
                try:
                    decision = input("ALFRED: Your choice: ").strip().lower()
                except (EOFError, KeyboardInterrupt):
                    print("\nALFRED: Memory suggestion dismissed.")
                    return

                if decision == "keep":
                    print("ALFRED:", save_memory(
                        suggestion["information"], category=suggestion["category"]
                    ))
                    return
                if decision == "no":
                    print("ALFRED: I won't save the new memory.")
                    return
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
                        print("ALFRED: Memory replaced. The previous version has been archived.")
                    else:
                        print("ALFRED: I couldn't replace that memory.")
                    return
                print("ALFRED: Choose 'replace ID', 'keep', or 'no'.")

        if approval in ("no", "n"):
            print("ALFRED: Understood. I won't save it.")
            return

        print("ALFRED: Please answer yes or no.")


def main():
    configure_logging()
    start_background_warmup()

    current_mode = "auto"
    voice_enabled = False
    voice_module = None
    services = _command_services()

    print("=" * 45)
    print("          ALFRED AI SYSTEM")
    print("=" * 45)
    print("ALFRED is online.")
    print("Local AI: NVIDIA Nemotron")
    print("Cloud AI: Groq")
    print(f"AI mode: {current_mode.upper()}")
    print("Type 'help' to see available commands.")
    print("Type 'exit' to shut down.")

    while True:
        print()
        try:
            if voice_enabled:
                try:
                    user_message = voice_module.listen_for_verified_command()
                except voice_module.VoiceInputError as error:
                    reason = str(error).casefold()
                    if "didn't hear anything" not in reason and "couldn't make out the words" not in reason:
                        print(f"ALFRED: {error}")
                    continue
                if not user_message:
                    continue
                # Echo accepted speech so the user can see what ALFRED heard.
                print(f"YOU (voice): {user_message}")
            else:
                user_message = input("YOU: ").strip()
        except (EOFError, KeyboardInterrupt):
            print("\nALFRED: Goodbye!")
            break

        if not user_message:
            continue

        command = handle_command(
            user_message, current_mode, services=services
        )
        if command is not None:
            if command.action == "exit":
                print("ALFRED: Goodbye!")
                break

            if command.action == "mode":
                current_mode = command.value
                print("ALFRED:", command.text)
                if voice_enabled:
                    try:
                        voice_module.speak(command.text)
                    except RuntimeError as error:
                        print(f"ALFRED: {error}")
                continue

            if command.action == "voice_on":
                if voice_enabled:
                    print("ALFRED: Voice mode is already active.")
                    continue
                try:
                    from interface import voice_assistant as voice_module_candidate
                except ImportError:
                    print(
                        "ALFRED: Voice support is not installed. "
                        "Run: python -m pip install -r requirements-voice.txt"
                    )
                    continue
                voice_module = voice_module_candidate
                try:
                    model_info = voice_module.warmup_verified_voice()
                except Exception as error:
                    print(f"ALFRED: Voice mode could not start: {error}")
                    voice_module = None
                    continue
                voice_enabled = True
                print(
                    "ALFRED: Voice mode activated. Speak normally; saying ALFRED "
                    "first is optional. Local speaker verification is active "
                    f"({model_info['device']} / {model_info['model']})."
                )
                try:
                    voice_module.speak(
                        "Voice mode activated. Speak normally; you do not need "
                        "to say ALFRED before each command."
                    )
                except RuntimeError as error:
                    print(f"ALFRED: {error}")
                continue

            if command.action == "voice_off":
                print("ALFRED:", command.text)
                if voice_enabled:
                    try:
                        voice_module.speak(command.text)
                    except RuntimeError as error:
                        print(f"ALFRED: {error}")
                voice_enabled = False
                voice_module = None
                continue

            print("ALFRED:", command.text)
            if voice_enabled:
                try:
                    voice_module.speak(command.text)
                except RuntimeError as error:
                    print(f"ALFRED: {error}")
            continue

        print("\nALFRED: Thinking...")
        try:
            reply = respond_to_message(
                user_message, current_mode, ai_function=ask_ai
            )
        except Exception as error:
            logging.getLogger(__name__).exception("AI response pipeline failed")
            print(f"ALFRED: I couldn't complete that request ({type(error).__name__}).")
            continue

        print(f"\nALFRED({reply.route}):", reply.text)
        if voice_enabled:
            try:
                voice_module.speak(reply.text)
            except RuntimeError as error:
                print(f"ALFRED: {error}")

        _offer_memory_suggestion(user_message)


if __name__ == "__main__":
    main()
