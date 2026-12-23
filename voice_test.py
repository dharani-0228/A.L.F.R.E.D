"""Manual end-to-end microphone and speaker check for ALFRED.

Run from the project root with: python voice_test.py
The captured audio is sent to Google's hosted speech-recognition service.
"""
from interface.voice_assistant import VoiceInputError, listen, speak


def main():
    print("=" * 48)
    print("             ALFRED VOICE TEST")
    print("=" * 48)
    print("This test uses your configured microphone and speaker.")
    print("Speech recognition sends the recorded audio to Google's online service.")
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
