"""Voice input and speech output for ALFRED.

Speech recognition currently uses Google's hosted recognition endpoint through
SpeechRecognition. Audio is sent to that service when listen() is called.
"""
import os

import pyttsx3
import speech_recognition as sr


# None tells SpeechRecognition/PyAudio to use Windows' current default input.
# This avoids saving a separate device index for each Bluetooth headset.
MICROPHONE_DEVICE_INDEX = None
SPEECH_LANGUAGE = os.getenv("ALFRED_SPEECH_LANGUAGE", "en-IN")

# Reuse the recognizer so its noise calibration and energy threshold persist
# between turns instead of recalibrating on every microphone activation.
_recognizer = sr.Recognizer()
_recognizer.dynamic_energy_threshold = True
_recognizer.pause_threshold = 0.7
_recognizer.non_speaking_duration = 0.4
_microphone_calibrated = False

# Keep one speech engine alive; starting a new engine for every reply adds delay.
_tts_engine = None


class VoiceInputError(RuntimeError):
    """Raised when microphone capture or speech recognition cannot complete."""


def listen(timeout=5, phrase_time_limit=10):
    """Record one spoken phrase and return the recognised text."""
    global _microphone_calibrated

    try:
        with sr.Microphone(device_index=MICROPHONE_DEVICE_INDEX) as source:
            print("ALFRED: Listening... Speak now.")
            if not _microphone_calibrated:
                _recognizer.adjust_for_ambient_noise(source, duration=0.3)
                _microphone_calibrated = True
            audio = _recognizer.listen(
                source,
                timeout=timeout,
                phrase_time_limit=phrase_time_limit,
            )
    except sr.WaitTimeoutError as exc:
        raise VoiceInputError("I didn't hear anything. Please try again.") from exc
    except (OSError, AttributeError) as exc:
        raise VoiceInputError(
            "I couldn't access the microphone. Check Windows microphone permissions "
            "and select the intended input device as the Windows default microphone."
        ) from exc

    try:
        recognised_text = _recognizer.recognize_google(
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
    """Speak text using one persistent system speech engine."""
    global _tts_engine

    if not isinstance(message, str) or not message.strip():
        return

    try:
        if _tts_engine is None:
            _tts_engine = pyttsx3.init()
        _tts_engine.say(message)
        _tts_engine.runAndWait()
    except Exception as exc:
        # Allow a later call to initialise a fresh engine after a TTS failure.
        _tts_engine = None
        raise RuntimeError(f"ALFRED speech output failed: {exc}") from exc
