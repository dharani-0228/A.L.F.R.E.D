"""Terminal interface for ALFRED.

Built-in commands and AI response handling are shared with the desktop app;
this module only owns terminal input, output and optional CLI voice prompts.
"""
from __future__ import annotations

import logging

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
                    user_message = voice_module.listen()
                except voice_module.VoiceInputError as error:
                    print(f"ALFRED: {error}")
                    continue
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
                if voice_module.SPEECH_RECOGNITION_MODE != "online":
                    print("ALFRED: Preparing local offline speech recognition...")
                    try:
                        model_info = voice_module.warmup_offline_recognition()
                    except voice_module.VoiceInputError as error:
                        if voice_module.SPEECH_RECOGNITION_MODE == "offline":
                            print(f"ALFRED: {error}")
                            voice_module = None
                            continue
                        print(
                            "ALFRED: Offline fallback is not ready; online "
                            f"recognition remains available. {error}"
                        )
                    else:
                        print(
                            "ALFRED: Local transcription ready "
                            f"({model_info['device']} / {model_info['model']})."
                        )
                voice_enabled = True
                if voice_module.SPEECH_RECOGNITION_MODE == "offline":
                    print("ALFRED: Voice mode activated. Microphone audio stays on this computer.")
                elif voice_module.SPEECH_RECOGNITION_MODE == "auto":
                    print("ALFRED: Voice mode activated. Online recognition has local fallback.")
                else:
                    print("ALFRED: Voice mode activated. Online speech recognition is enabled.")
                try:
                    voice_module.speak("Voice mode activated. I am listening.")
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
