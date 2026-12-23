"""Manual end-to-end microphone and speaker check for ALFRED.

Run from the project root with: python voice_test.py
Online mode sends audio to Google; offline mode keeps it on this computer.
"""
from interface.voice_assistant import (
    MICROPHONE_DEVICE_INDEX, VoiceInputError, listen, speak,
    prepare_offline_recognition,
    audio_device_status,
    offline_recognition_info, SPEECH_RECOGNITION_MODE, get_last_voice_timings,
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
        info = offline_recognition_info()
        print(f"OFFLINE SPEECH RECOGNITION READY: {model_name}")
        print(f"Execution device: {info['device']} ({info['compute_type']})")
        print("The model has been loaded and warmed up.")
        print("You can now use ALFRED voice mode without an internet connection.")
        return

    print("=" * 48)
    print("             ALFRED VOICE TEST")
    print("=" * 48)
    print("This test uses your configured microphone and speaker.")
    print(f"Speech recognition mode: {SPEECH_RECOGNITION_MODE.upper()}")
    print("Offline mode keeps microphone audio on this computer.")
    status = audio_device_status()
    devices = status.get("microphones", [])
    selected_input = status.get("selected_microphone") or {}
    selected_index = selected_input.get("index")
    if devices:
        print("\nAvailable recording devices:")
        for device in devices:
            index, name = device["index"], device["name"]
            selected = "  < ALFRED WILL USE THIS >" if index == selected_index else ""
            print(f"  [{index}] {name}{selected}")
    else:
        print("No input devices could be enumerated; ALFRED will try the Windows default.")

    speakers = status.get("speakers", [])
    default_speaker = status.get("default_speaker") or {}
    print("\nAvailable playback devices:")
    if speakers:
        for device in speakers:
            index, name = device["index"], device["name"]
            selected = "  < WINDOWS DEFAULT OUTPUT >" if index == default_speaker.get("index") else ""
            print(f"  [{index}] {name}{selected}")
    else:
        print("No output devices could be enumerated; local speech uses the Windows default.")
    input("Press Enter when you are ready...")

    try:
        recognised = listen(timeout=10, phrase_time_limit=14)
    except VoiceInputError as error:
        print(f"MICROPHONE TEST FAILED: {error}")
        return

    print(f"MICROPHONE TEST PASSED: {recognised}")
    timings = get_last_voice_timings()
    if timings:
        print(
            "Recognition timing: "
            f"{timings.get('recognition_seconds', 0.0):.2f}s "
            f"({timings.get('method', 'unknown')})"
        )
        print(
            f"Microphone capture: {timings.get('capture_seconds', 0.0):.2f}s; "
            f"recorded phrase: {timings.get('recording_seconds', 0.0):.2f}s"
        )
    try:
        speak(f"I heard you say: {recognised}")
    except RuntimeError as error:
        print(f"SPEAKER TEST FAILED: {error}")
        return

    print("SPEAKER TEST PASSED.")
    print("ALFRED voice input and output are ready.")


if __name__ == "__main__":
    main()
