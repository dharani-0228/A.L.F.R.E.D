from threading import get_ident
from types import SimpleNamespace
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


def test_listen_returns_recognised_text_and_calibrates_once(monkeypatch):
    recognizer = MagicMock()
    recognizer.recognize_google.return_value = "Hello ALFRED"
    recognizer.listen.return_value = object()

    monkeypatch.setattr(voice_assistant, "_recognizer", recognizer)
    monkeypatch.setattr(voice_assistant, "_microphone_calibrated", False)
    monkeypatch.setattr(
        voice_assistant.sr, "Microphone", lambda **kwargs: FakeMicrophone()
    )

    assert voice_assistant.listen() == "Hello ALFRED"
    recognizer.adjust_for_ambient_noise.assert_called_once_with(
        recognizer.adjust_for_ambient_noise.call_args.args[0],
        duration=voice_assistant.AMBIENT_CALIBRATION_SECONDS,
    )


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



def test_voice_capture_uses_low_latency_listening_defaults():
    assert voice_assistant.LISTEN_TIMEOUT == 3
    assert voice_assistant.PHRASE_TIME_LIMIT == 12
    assert voice_assistant.AMBIENT_CALIBRATION_SECONDS == 0.5
    assert voice_assistant._recognizer.pause_threshold == 0.65
    assert voice_assistant._recognizer.non_speaking_duration == 0.35
    assert voice_assistant._recognizer.operation_timeout == 8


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


def test_speech_engine_is_created_and_used_on_one_worker_thread(monkeypatch):
    engine = MagicMock()
    engine.getProperty.side_effect = lambda name: [] if name == "voices" else None
    calls = []
    engine.say.side_effect = lambda text: calls.append(("say", text, get_ident()))
    engine.runAndWait.side_effect = lambda: calls.append(("play", None, get_ident()))

    monkeypatch.setattr(
        voice_assistant.pyttsx3, "init",
        lambda driverName=None: engine,
    )
    monkeypatch.setattr(voice_assistant.os, "name", "posix")

    worker = voice_assistant.SpeechOutput(startup_timeout=3)
    try:
        worker.speak("Hello ALFRED")
        worker.speak("I am listening.")
    finally:
        worker.close()

    assert [item[1] for item in calls if item[0] == "say"] == [
        "Hello ALFRED", "I am listening."
    ]
    thread_ids = {item[2] for item in calls}
    assert len(thread_ids) == 1
    assert get_ident() not in thread_ids


def test_speak_uses_the_persistent_local_worker(monkeypatch):
    worker = MagicMock()
    monkeypatch.setattr(
        voice_assistant, "_get_speech_output", lambda: worker
    )

    voice_assistant.speak("Hello")

    worker.speak.assert_called_once_with("Hello")


def test_speak_ignores_empty_text_without_starting_engine(monkeypatch):
    worker = MagicMock()
    monkeypatch.setattr(
        voice_assistant, "_get_speech_output",
        lambda: (_ for _ in ()).throw(AssertionError("must not initialise")),
    )

    voice_assistant.speak("  ")
    worker.speak.assert_not_called()


def test_preferred_voice_selects_female_indian_voice():
    indian = SimpleNamespace(
        id="heera", name="Microsoft Heera", gender="Female",
        languages=[b"en-IN"],
    )
    male = SimpleNamespace(
        id="david", name="Microsoft David", gender="Male",
        languages=[b"en-US"],
    )
    engine = MagicMock()
    engine.getProperty.return_value = [male, indian]

    selected = voice_assistant._select_preferred_voice(engine)

    assert selected == "heera"
    engine.setProperty.assert_called_once_with("voice", "heera")


def test_speech_text_is_cleaned_for_spoken_replies():
    tick = chr(96)
    message = (
        "## Summary\n"
        "- **Ready**\n"
        "Use " + tick + "mode local" + tick + ".\n"
        + tick * 3 + "python\nprint('hello')\n" + tick * 3 + "\n"
        "[Documentation](https://example.com)"
    )

    spoken = voice_assistant.prepare_speech_text(message)

    assert "Summary" in spoken
    assert "Ready" in spoken
    assert "mode local" in spoken
    assert "Code is displayed in the chat." in spoken
    assert "print('hello')" not in spoken
    assert "Documentation" in spoken
    assert "https://" not in spoken
    assert "##" not in spoken
    assert "**" not in spoken



def test_quiet_audio_is_amplified_without_clipping():
    from array import array

    samples = array("h", [0, 900, -1400, 2200, -2600, 700])
    audio = sr.AudioData(samples.tobytes(), 16000, 2)

    boosted = voice_assistant._boost_quiet_audio(audio)
    output = array("h")
    output.frombytes(boosted.get_raw_data(convert_width=2))

    assert max(abs(value) for value in output) > 2600
    assert max(abs(value) for value in output) <= 32767


def test_loud_audio_is_not_amplified_again():
    from array import array

    samples = array("h", [0, 15000, -18000, 9000])
    audio = sr.AudioData(samples.tobytes(), 16000, 2)

    assert voice_assistant._boost_quiet_audio(audio).get_raw_data(convert_width=2) == (
        audio.get_raw_data(convert_width=2)
    )



def test_connected_bluetooth_microphone_is_preferred_automatically(monkeypatch):
    recognizer = MagicMock()
    recognizer.recognize_google.return_value = "Hello from Bluetooth"
    recognizer.listen.return_value = object()
    microphone_calls = []

    def fake_microphone(**kwargs):
        microphone_calls.append(kwargs)
        return FakeMicrophone()

    monkeypatch.setattr(voice_assistant, "MICROPHONE_DEVICE_INDEX", None)
    monkeypatch.setattr(
        voice_assistant, "_available_input_devices",
        lambda: [
            (0, "Microphone Array (Built-in)"),
            (5, "Headset (Bluetooth Hands-Free AG Audio)"),
        ],
    )
    monkeypatch.setattr(voice_assistant, "_recognizer", recognizer)
    monkeypatch.setattr(voice_assistant, "_microphone_calibrated", True)
    monkeypatch.setattr(voice_assistant, "_last_microphone_device_index", 5)
    monkeypatch.setattr(voice_assistant.sr, "Microphone", fake_microphone)

    assert voice_assistant.select_microphone_device() == 5
    assert voice_assistant.listen() == "Hello from Bluetooth"
    assert microphone_calls == [{"device_index": 5}]


def test_windows_default_is_used_when_no_bluetooth_microphone_is_connected(monkeypatch):
    monkeypatch.setattr(voice_assistant, "MICROPHONE_DEVICE_INDEX", None)
    monkeypatch.setattr(
        voice_assistant, "_available_input_devices",
        lambda: [(0, "Microphone Array (Built-in)")],
    )

    assert voice_assistant.select_microphone_device() is None


def test_explicit_microphone_setting_overrides_bluetooth_auto_selection(monkeypatch):
    monkeypatch.setattr(voice_assistant, "MICROPHONE_DEVICE_INDEX", 2)
    monkeypatch.setattr(
        voice_assistant, "_available_input_devices",
        lambda: [(5, "Bluetooth Hands-Free Headset")],
    )

    assert voice_assistant.select_microphone_device() == 2

def test_auto_mode_falls_back_to_offline_recognition_when_google_is_unavailable(monkeypatch):
    recognizer = MagicMock()
    recognizer.recognize_google.side_effect = sr.RequestError("offline")
    recognizer.listen.return_value = object()
    monkeypatch.setattr(voice_assistant, "SPEECH_RECOGNITION_MODE", "auto")
    monkeypatch.setattr(voice_assistant, "_recognizer", recognizer)
    monkeypatch.setattr(voice_assistant, "_microphone_calibrated", True)
    monkeypatch.setattr(voice_assistant.sr, "Microphone", lambda **kwargs: FakeMicrophone())
    monkeypatch.setattr(voice_assistant, "_recognize_offline", lambda audio: "Offline words")
    monkeypatch.setattr(voice_assistant, "_boost_quiet_audio", lambda audio: audio)

    assert voice_assistant.listen() == "Offline words"
    recognizer.recognize_google.assert_called_once()


def test_offline_mode_never_sends_audio_to_google(monkeypatch):
    recognizer = MagicMock()
    recognizer.listen.return_value = object()
    monkeypatch.setattr(voice_assistant, "SPEECH_RECOGNITION_MODE", "offline")
    monkeypatch.setattr(voice_assistant, "_recognizer", recognizer)
    monkeypatch.setattr(voice_assistant, "_microphone_calibrated", True)
    monkeypatch.setattr(voice_assistant.sr, "Microphone", lambda **kwargs: FakeMicrophone())
    monkeypatch.setattr(voice_assistant, "_recognize_offline", lambda audio: "Private offline words")
    monkeypatch.setattr(voice_assistant, "_boost_quiet_audio", lambda audio: audio)

    assert voice_assistant.listen() == "Private offline words"
    recognizer.recognize_google.assert_not_called()


def test_offline_recognition_requires_cached_model(monkeypatch):
    monkeypatch.setattr(voice_assistant, "_offline_model", None)
    monkeypatch.setattr(voice_assistant, "_get_offline_speech_model",
                        lambda: (_ for _ in ()).throw(voice_assistant.VoiceInputError("prepare model")))
    with pytest.raises(voice_assistant.VoiceInputError, match="prepare model"):
        voice_assistant.prepare_offline_recognition()

