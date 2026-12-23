"""Manual end-to-end microphone and speaker check for ALFRED.

Run from the project root with: python voice_test.py
Online mode sends audio to Google; offline mode keeps it on this computer.
"""
from interface.voice_assistant import (
    MICROPHONE_DEVICE_INDEX, VoiceInputError, list_microphones, listen, speak,
    select_microphone_device, prepare_offline_recognition,
)


def main():
    import sys

    if "--prepare-offline" in sys.argv:
        print("Preparing ALFRED offline speech recognition...")
        print("The Whisper model is downloaded once and cached on this computer.")
        try:
            model_name = prepare_offline_recognition()
        except VoiceInputError as error:
            print(f"OFFLINE MODEL PREPARATION FAILED: {error}")
            return
        print(f"OFFLINE SPEECH RECOGNITION READY: {model_name}")
        print("You can now use ALFRED voice mode without an internet connection.")
        return

    print("=" * 48)
    print("             ALFRED VOICE TEST")
    print("=" * 48)
    print("This test uses your configured microphone and speaker.")
    print("Set ALFRED_SPEECH_RECOGNITION=offline to keep microphone audio local.")
    print("Speech recognition uses Google online first, then local Whisper if offline.")
    devices = list_microphones()
    if devices:
        print("\nAvailable recording devices:")
        selected_index = select_microphone_device()
        for index, name in devices:
            selected = "  < ALFRED WILL USE THIS >" if index == selected_index else ""
            print(f"  [{index}] {name}{selected}")
        if selected_index is None:
            print("  ALFRED will use the Windows default recording device.")
    else:
        print("Could not enumerate microphone names; ALFRED will use the Windows default.")
    input("Press Enter when you are ready...")

    try:
        recognised = listen(timeout=10, phrase_time_limit=14)
    except VoiceInputError as error:
        print(f"MICROPHONE TEST FAILED: {error}")
        return

    print(f"MICROPHONE TEST PASSED: {recognised}")
    try:
        speak(f"I heard you say: {recognised}")
    except RuntimeError as error:
        print(f"SPEAKER TEST FAILED: {error}")
        return

    print("SPEAKER TEST PASSED.")
    print("ALFRED voice input and output are ready.")


if __name__ == "__main__":
    main()
