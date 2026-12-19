from unittest.mock import MagicMock

import pytest

sr = pytest.importorskip("speech_recognition")
pytest.importorskip("pyttsx3")

from interface import voice_assistant


class FakeMicrophone:
    def __enter__(self):
        return object()

    def __exit__(self, *args):
        return False


def test_listen_returns_recognised_text(monkeypatch):
    recognizer = MagicMock()
    recognizer.recognize_google.return_value = "Hello ALFRED"
    recognizer.listen.return_value = object()

    monkeypatch.setattr(voice_assistant, "_recognizer", recognizer)
    monkeypatch.setattr(voice_assistant, "_microphone_calibrated", False)
    monkeypatch.setattr(
        voice_assistant.sr, "Microphone", lambda **kwargs: FakeMicrophone()
    )

    assert voice_assistant.listen() == "Hello ALFRED"
    recognizer.adjust_for_ambient_noise.assert_called_once()


def test_listen_does_not_recalibrate_each_turn(monkeypatch):
    recognizer = MagicMock()
    recognizer.recognize_google.return_value = "Second turn"
    recognizer.listen.return_value = object()

    monkeypatch.setattr(voice_assistant, "_recognizer", recognizer)
    monkeypatch.setattr(voice_assistant, "_microphone_calibrated", True)
    monkeypatch.setattr(
        voice_assistant.sr, "Microphone", lambda **kwargs: FakeMicrophone()
    )

    assert voice_assistant.listen() == "Second turn"
    recognizer.adjust_for_ambient_noise.assert_not_called()


def test_listen_reports_no_speech(monkeypatch):
    recognizer = MagicMock()
    recognizer.listen.side_effect = sr.WaitTimeoutError()

    monkeypatch.setattr(voice_assistant, "_recognizer", recognizer)
    monkeypatch.setattr(voice_assistant, "_microphone_calibrated", True)
    monkeypatch.setattr(
        voice_assistant.sr, "Microphone", lambda **kwargs: FakeMicrophone()
    )

    with pytest.raises(voice_assistant.VoiceInputError, match="didn't hear"):
        voice_assistant.listen()


def test_speak_uses_text_to_speech(monkeypatch):
    engine = MagicMock()
    monkeypatch.setattr(voice_assistant, "_tts_engine", engine)

    voice_assistant.speak("Hello")

    engine.say.assert_called_once_with("Hello")
    engine.runAndWait.assert_called_once()


def test_speak_ignores_empty_text(monkeypatch):
    init = MagicMock()
    monkeypatch.setattr(voice_assistant, "_tts_engine", None)
    monkeypatch.setattr(voice_assistant.pyttsx3, "init", init)

    voice_assistant.speak("  ")

    init.assert_not_called()

def test_listen_uses_windows_default_microphone(monkeypatch):
    recognizer = MagicMock()
    recognizer.recognize_google.return_value = "Using default microphone"
    recognizer.listen.return_value = object()
    microphone_calls = []

    def fake_microphone(**kwargs):
        microphone_calls.append(kwargs)
        return FakeMicrophone()

    monkeypatch.setattr(voice_assistant, "_recognizer", recognizer)
    monkeypatch.setattr(voice_assistant, "_microphone_calibrated", True)
    monkeypatch.setattr(voice_assistant.sr, "Microphone", fake_microphone)

    assert voice_assistant.listen() == "Using default microphone"
    assert microphone_calls == [{"device_index": None}]
