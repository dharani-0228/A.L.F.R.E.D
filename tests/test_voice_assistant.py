from unittest.mock import MagicMock

import pytest
import speech_recognition as sr

from interface import voice_assistant


def test_listen_returns_recognised_text(monkeypatch):
    recognizer = MagicMock()
    recognizer.recognize_google.return_value = "Hello ALFRED"
    recognizer.listen.return_value = object()
    recognizer_instance = MagicMock()
    recognizer_instance.__enter__.return_value = recognizer_instance
    recognizer_instance.__exit__.return_value = False

    class FakeMicrophone:
        def __enter__(self):
            return object()

        def __exit__(self, *args):
            return False

    monkeypatch.setattr(voice_assistant.sr, "Recognizer", lambda: recognizer)
    monkeypatch.setattr(voice_assistant.sr, "Microphone", lambda **kwargs: FakeMicrophone())
    monkeypatch.setattr(recognizer, "adjust_for_ambient_noise", lambda *args, **kwargs: None)
    monkeypatch.setattr(recognizer, "listen", lambda *args, **kwargs: object())

    assert voice_assistant.listen() == "Hello ALFRED"


def test_listen_reports_no_speech(monkeypatch):
    recognizer = MagicMock()
    monkeypatch.setattr(voice_assistant.sr, "Recognizer", lambda: recognizer)

    class FakeMicrophone:
        def __enter__(self):
            return object()

        def __exit__(self, *args):
            return False

    monkeypatch.setattr(voice_assistant.sr, "Microphone", lambda **kwargs: FakeMicrophone())
    monkeypatch.setattr(recognizer, "adjust_for_ambient_noise", lambda *args, **kwargs: None)
    recognizer.listen.side_effect = sr.WaitTimeoutError()

    with pytest.raises(voice_assistant.VoiceInputError, match="didn't hear"):
        voice_assistant.listen()


def test_speak_uses_text_to_speech(monkeypatch):
    engine = MagicMock()
    monkeypatch.setattr(voice_assistant.pyttsx3, "init", lambda: engine)

    voice_assistant.speak("Hello")

    engine.say.assert_called_once_with("Hello")
    engine.runAndWait.assert_called_once()
    engine.stop.assert_called_once()


def test_speak_ignores_empty_text(monkeypatch):
    init = MagicMock()
    monkeypatch.setattr(voice_assistant.pyttsx3, "init", init)

    voice_assistant.speak("  ")

    init.assert_not_called()
