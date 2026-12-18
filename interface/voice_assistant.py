"""Voice input and speech output for ALFRED.

Speech recognition currently uses Google's hosted recognition endpoint through
SpeechRecognition. Audio is sent to that service when listen() is called.
"""
import os

import pyttsx3
import speech_recognition as sr


# This was the built-in Realtek microphone on the developer's laptop.
# Change this index if Windows enumerates microphones differently.
MICROPHONE_DEVICE_INDEX = int(os.getenv("ALFRED_MICROPHONE_INDEX", "1"))
SPEECH_LANGUAGE = os.getenv("ALFRED_SPEECH_LANGUAGE", "en-IN")


class VoiceInputError(RuntimeError):
    """Raised when microphone capture or speech recognition cannot complete."""


def listen(timeout=8, phrase_time_limit=12):
    """Record one spoken phrase and return the recognised text."""
    recognizer = sr.Recognizer()

    try:
        with sr.Microphone(device_index=MICROPHONE_DEVICE_INDEX) as source:
            print("ALFRED: Listening... Speak now.")
            recognizer.adjust_for_ambient_noise(source, duration=0.5)
            audio = recognizer.listen(
                source,
                timeout=timeout,
                phrase_time_limit=phrase_time_limit,
            )
    except sr.WaitTimeoutError as exc:
        raise VoiceInputError("I didn't hear anything. Please try again.") from exc
    except (OSError, AttributeError) as exc:
        raise VoiceInputError(
            "I couldn't access the microphone. Check Windows microphone permissions "
            "and the ALFRED_MICROPHONE_INDEX setting."
        ) from exc

    try:
        recognised_text = recognizer.recognize_google(
            audio,
            language=SPEECH_LANGUAGE,
        )
    except sr.UnknownValueError as exc:
        raise VoiceInputError("I couldn't understand that. Please speak again.") from exc
    except sr.RequestError as exc:
        raise VoiceInputError(
            "Speech recognition service is unavailable. Check your internet connection."
        ) from exc

    recognised_text = recognised_text.strip()
    if not recognised_text:
        raise VoiceInputError("I didn't recognise any words. Please try again.")

    print(f"YOU (voice): {recognised_text}")
    return recognised_text


def speak(message):
    """Speak a text response using the computer's installed system voices."""
    if not isinstance(message, str) or not message.strip():
        return

    try:
        engine = pyttsx3.init()
        engine.say(message)
        engine.runAndWait()
        engine.stop()
    except Exception as exc:
        raise RuntimeError(f"ALFRED speech output failed: {exc}") from exc
