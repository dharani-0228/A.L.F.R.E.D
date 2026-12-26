from threading import Event, get_ident
import sys
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

sr = pytest.importorskip("speech_recognition")
pytest.importorskip("pyttsx3")

from interface import voice_assistant  # noqa: E402


class FakeMicrophone:
    def __enter__(self):
        return object()

    def __exit__(self, *args):
        return False


def test_listen_returns_recognised_text_and_calibrates_once(monkeypatch):
    recognizer = MagicMock()
    recognizer.recognize_google.return_value = "Hello ALFRED"
    recognizer.listen.return_value = sr.AudioData(bytes(320), 16000, 2)

    monkeypatch.setattr(voice_assistant, "SPEECH_RECOGNITION_MODE", "online")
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
    recognizer.listen.return_value = sr.AudioData(bytes(320), 16000, 2)

    monkeypatch.setattr(voice_assistant, "SPEECH_RECOGNITION_MODE", "online")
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
    assert voice_assistant.AMBIENT_CALIBRATION_SECONDS == 1.0
    assert voice_assistant._recognizer.pause_threshold == 0.58
    assert voice_assistant._recognizer.non_speaking_duration == 0.30
    assert voice_assistant._recognizer.operation_timeout == 8


def test_microphone_calibration_caps_a_noisy_threshold(monkeypatch):
    recognizer = MagicMock()
    recognizer.energy_threshold = 2500
    recognizer.adjust_for_ambient_noise.side_effect = (
        lambda _source, duration: setattr(recognizer, "energy_threshold", 2500)
    )
    monkeypatch.setattr(voice_assistant, "_recognizer", recognizer)
    monkeypatch.setattr(voice_assistant, "_microphone_calibrated", False)
    monkeypatch.setattr(
        voice_assistant, "_audio_device_inventory",
        lambda: {"inputs": [{"index": 4, "name": "Laptop Microphone"}], "outputs": []},
    )
    monkeypatch.setattr(
        voice_assistant, "_microphone_device_candidates", lambda _inventory: [4]
    )
    monkeypatch.setattr(
        voice_assistant.sr, "Microphone", lambda **kwargs: FakeMicrophone()
    )

    result = voice_assistant.calibrate_microphone()

    assert result["device_index"] == 4
    assert result["energy_threshold"] == 900
    assert voice_assistant._microphone_calibrated is True


def test_online_mode_still_warms_local_transcription_first(monkeypatch):
    monkeypatch.setattr(voice_assistant, "SPEECH_RECOGNITION_MODE", "online")
    expected = {"model": "small", "device": "cuda", "compute_type": "float16", "mode": "online"}
    monkeypatch.setattr(
        voice_assistant, "_warmup_cached_offline_model", lambda: expected
    )

    assert voice_assistant.warmup_offline_recognition() == expected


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
    recognizer.listen.return_value = sr.AudioData(bytes(320), 16000, 2)
    microphone_calls = []

    def fake_microphone(**kwargs):
        microphone_calls.append(kwargs)
        return FakeMicrophone()

    monkeypatch.setattr(voice_assistant, "SPEECH_RECOGNITION_MODE", "online")
    monkeypatch.setattr(voice_assistant, "_recognizer", recognizer)
    monkeypatch.setattr(voice_assistant, "_microphone_calibrated", True)
    monkeypatch.setattr(voice_assistant.sr, "Microphone", fake_microphone)

    assert voice_assistant.listen() == "Using default microphone"
    assert microphone_calls == [{"device_index": None}]


def test_speech_engine_is_created_and_used_on_one_worker_thread(monkeypatch):
    monkeypatch.setattr(voice_assistant, "default_speaker_name", lambda: None)
    monkeypatch.setattr(voice_assistant, "_speaker_device_candidates", lambda _inventory=None: [])
    engine = MagicMock()
    engine.getProperty.side_effect = lambda name: [] if name == "voices" else None
    engine.isBusy.side_effect = [True, True, False, True, True, False]
    calls = []
    engine.say.side_effect = lambda text: calls.append(("say", text, get_ident()))
    engine.startLoop.side_effect = lambda external: calls.append(("start", external, get_ident()))
    engine.iterate.side_effect = lambda: calls.append(("iterate", None, get_ident()))
    engine.endLoop.side_effect = lambda: calls.append(("end", None, get_ident()))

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
    assert sum(item[0] == "start" for item in calls) == 2
    assert sum(item[0] == "end" for item in calls) == 2
    thread_ids = {item[2] for item in calls}
    assert len(thread_ids) == 1
    assert get_ident() not in thread_ids


def test_speech_engine_can_be_interrupted_on_its_worker_thread():
    interrupt_event = Event()
    engine = MagicMock()
    engine.isBusy.side_effect = [True, True]
    engine.iterate.side_effect = interrupt_event.set

    interrupted = voice_assistant._speak_engine_interruptibly(
        engine, "A long response", interrupt_event
    )

    assert interrupted is True
    engine.stop.assert_called_once()
    engine.startLoop.assert_called_once_with(False)
    engine.endLoop.assert_called_once()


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



def _audio_inventory(inputs, default_input=None, outputs=None, default_output=None):
    return {
        "inputs": [
            {"index": index, "name": name, "channels": channels, "sample_rate": 48000.0}
            for index, name, channels in inputs
        ],
        "outputs": [
            {"index": index, "name": name, "channels": channels, "sample_rate": 48000.0}
            for index, name, channels in (outputs or [])
        ],
        "default_input": default_input,
        "default_output": default_output,
    }


def test_any_connected_tws_microphone_is_preferred_over_laptop_default(monkeypatch):
    inventory = _audio_inventory(
        [
            (0, "Microphone Array (Built-in)", 2),
            (5, "Headset (Bluetooth Hands-Free AG Audio)", 1),
        ],
        default_input={"index": 0, "name": "Microphone Array (Built-in)"},
    )
    monkeypatch.setattr(voice_assistant, "MICROPHONE_DEVICE_INDEX", None)
    monkeypatch.setattr(voice_assistant, "MICROPHONE_DEVICE_NAME", "")
    monkeypatch.setattr(voice_assistant, "_audio_device_inventory", lambda: inventory)
    assert voice_assistant.select_microphone_device() == 5


def test_stale_microphone_index_is_ignored_and_connected_tws_is_used(monkeypatch):
    inventory = _audio_inventory(
        [
            (1, "Microphone Array (Built-in)", 2),
            (7, "Headset (JBL Tune Beam 2)", 1),
        ],
        default_input={"index": 1, "name": "Microphone Array (Built-in)"},
    )
    monkeypatch.setattr(voice_assistant, "MICROPHONE_DEVICE_INDEX", 32)
    monkeypatch.setattr(voice_assistant, "MICROPHONE_DEVICE_NAME", "")
    monkeypatch.setattr(voice_assistant, "_audio_device_inventory", lambda: inventory)
    assert voice_assistant.select_microphone_device() == 7


def test_named_microphone_preference_survives_device_reindexing(monkeypatch):
    inventory = _audio_inventory(
        [
            (2, "Microphone Array (Built-in)", 2),
            (11, "Headset (JBL Tune Beam 2)", 1),
        ],
        default_input={"index": 2, "name": "Microphone Array (Built-in)"},
    )
    monkeypatch.setattr(voice_assistant, "MICROPHONE_DEVICE_INDEX", None)
    monkeypatch.setattr(voice_assistant, "MICROPHONE_DEVICE_NAME", "JBL Tune Beam 2")
    monkeypatch.setattr(voice_assistant, "_audio_device_inventory", lambda: inventory)
    assert voice_assistant.select_microphone_device() == 11


def test_devices_without_input_channels_are_never_selected(monkeypatch):
    inventory = _audio_inventory(
        [(4, "Microphone Array (Built-in)", 2)],
        default_input={"index": 32, "name": "Headset (JBL Tune Beam 2)"},
    )
    monkeypatch.setattr(voice_assistant, "MICROPHONE_DEVICE_INDEX", None)
    monkeypatch.setattr(voice_assistant, "MICROPHONE_DEVICE_NAME", "")
    monkeypatch.setattr(voice_assistant, "_audio_device_inventory", lambda: inventory)
    assert voice_assistant.select_microphone_device() == 4


def test_capture_falls_back_when_preferred_microphone_cannot_open(monkeypatch):
    recognizer = MagicMock()
    recognizer.recognize_google.return_value = "Fallback microphone worked"
    recognizer.listen.return_value = sr.AudioData(bytes(320), 16000, 2)
    microphone_calls = []

    class SelectiveMicrophone(FakeMicrophone):
        def __init__(self, device_index):
            self.device_index = device_index

        def __enter__(self):
            microphone_calls.append(self.device_index)
            if self.device_index == 0:
                raise OSError("device disappeared")
            return object()

    inventory = _audio_inventory(
        [
            (0, "Headset (JBL Tune Beam 2)", 1),
            (1, "Microphone Array (Built-in)", 2),
        ],
        default_input={"index": 0, "name": "Headset (JBL Tune Beam 2)"},
    )
    monkeypatch.setattr(voice_assistant, "_audio_device_inventory", lambda: inventory)
    monkeypatch.setattr(voice_assistant, "MICROPHONE_DEVICE_INDEX", None)
    monkeypatch.setattr(voice_assistant, "MICROPHONE_DEVICE_NAME", "")
    monkeypatch.setattr(voice_assistant, "SPEECH_RECOGNITION_MODE", "online")
    monkeypatch.setattr(voice_assistant, "_recognizer", recognizer)
    monkeypatch.setattr(voice_assistant, "_microphone_calibrated", True)
    monkeypatch.setattr(
        voice_assistant.sr, "Microphone",
        lambda device_index=None: SelectiveMicrophone(device_index),
    )

    assert voice_assistant.listen() == "Fallback microphone worked"
    assert microphone_calls == [0, 1]


def test_audio_status_lists_microphones_and_speakers(monkeypatch):
    inventory = _audio_inventory(
        [(2, "JBL microphone", 1)],
        default_input={"index": 2, "name": "JBL microphone"},
        outputs=[(6, "JBL speakers", 2)],
        default_output={"index": 6, "name": "JBL speakers"},
    )
    monkeypatch.setattr(voice_assistant, "_audio_device_inventory", lambda: inventory)
    status = voice_assistant.audio_device_status()
    assert status["selected_microphone"]["name"] == "JBL microphone"
    assert status["default_speaker"]["name"] == "JBL speakers"
    assert voice_assistant.list_speakers() == [(6, "JBL speakers")]


def test_any_tws_speaker_is_preferred_over_laptop_default(monkeypatch):
    inventory = _audio_inventory(
        [
            (0, "Microphone Array (Realtek Audio)", 2),
            (5, "Headset (Bluetooth Hands-Free AG Audio)", 1),
        ],
        default_input={"index": 0, "name": "Microphone Array (Realtek Audio)"},
        outputs=[
            (3, "Speakers (Realtek Audio)", 2),
            (6, "Headphones (Bluetooth Stereo Audio)", 2),
        ],
        default_output={"index": 3, "name": "Speakers (Realtek Audio)"},
    )
    monkeypatch.setattr(voice_assistant, "MICROPHONE_DEVICE_INDEX", None)
    monkeypatch.setattr(voice_assistant, "MICROPHONE_DEVICE_NAME", "")
    monkeypatch.setattr(voice_assistant, "_audio_device_inventory", lambda: inventory)

    assert voice_assistant.select_microphone_device() == 5
    assert voice_assistant.select_speaker_device()["index"] == 6


def test_laptop_audio_is_selected_when_no_headset_is_connected(monkeypatch):
    inventory = _audio_inventory(
        [(0, "Microphone Array (Realtek Audio)", 2)],
        default_input={"index": 0, "name": "Microphone Array (Realtek Audio)"},
        outputs=[(3, "Speakers (Realtek Audio)", 2)],
        default_output={"index": 3, "name": "Speakers (Realtek Audio)"},
    )
    monkeypatch.setattr(voice_assistant, "MICROPHONE_DEVICE_INDEX", None)
    monkeypatch.setattr(voice_assistant, "MICROPHONE_DEVICE_NAME", "")
    monkeypatch.setattr(voice_assistant, "_audio_device_inventory", lambda: inventory)

    assert voice_assistant.select_microphone_device() == 0
    assert voice_assistant.select_speaker_device()["index"] == 3


def test_wake_word_must_be_at_the_start_of_the_transcript():
    assert voice_assistant.extract_wake_command("Hey ALFRED, open calculator") == (
        "open calculator"
    )
    assert voice_assistant.extract_wake_command("ALFRED what time is it") == (
        "what time is it"
    )
    assert voice_assistant.extract_wake_command("ALFRED") == ""
    assert voice_assistant.extract_wake_command("someone said ALFRED") is None


def test_local_only_wake_recognition_never_calls_online_google(monkeypatch):
    recognizer = MagicMock()
    recognizer.listen.return_value = sr.AudioData(bytes(320), 16000, 2)
    monkeypatch.setattr(voice_assistant, "SPEECH_RECOGNITION_MODE", "online")
    monkeypatch.setattr(voice_assistant, "_recognizer", recognizer)
    monkeypatch.setattr(voice_assistant, "_microphone_calibrated", True)
    offline_calls = []
    monkeypatch.setattr(
        voice_assistant, "_recognize_offline",
        lambda _audio: offline_calls.append(True) or "ALFRED open calculator",
    )
    monkeypatch.setattr(
        voice_assistant.sr, "Microphone", lambda **kwargs: FakeMicrophone()
    )

    assert voice_assistant.listen(local_only=True) == "ALFRED open calculator"
    assert offline_calls == [True]
    recognizer.recognize_google.assert_not_called()


def test_verified_listener_rejects_unenrolled_speaker_without_wake_word(monkeypatch):
    audio = sr.AudioData(bytes(64000), 16000, 2)
    monkeypatch.setattr(voice_assistant, "listen", lambda **_kwargs: ("What time is it?", audio))
    security = SimpleNamespace(verify_speaker=lambda *_args: (False, 0.22))
    monkeypatch.setitem(sys.modules, "interface.voice_security", security)
    assert voice_assistant.listen_for_verified_command() is None


def test_verified_listener_accepts_enrolled_speaker_without_wake_word(monkeypatch):
    audio = sr.AudioData(bytes(64000), 16000, 2)
    monkeypatch.setattr(voice_assistant, "listen", lambda **_kwargs: ("Open calculator", audio))
    security = SimpleNamespace(verify_speaker=lambda *_args: (True, 0.91))
    monkeypatch.setitem(sys.modules, "interface.voice_security", security)
    assert voice_assistant.listen_for_verified_command() == "Open calculator"


def test_verified_listener_strips_optional_wake_word(monkeypatch):
    audio = sr.AudioData(bytes(64000), 16000, 2)
    monkeypatch.setattr(voice_assistant, "listen", lambda **_kwargs: ("Hey ALFRED, open calculator", audio))
    security = SimpleNamespace(verify_speaker=lambda *_args: (True, 0.91))
    monkeypatch.setitem(sys.modules, "interface.voice_security", security)
    assert voice_assistant.listen_for_verified_command() == "open calculator"


def test_verified_listener_rejects_another_speaker(monkeypatch):
    audio = sr.AudioData(bytes(64000), 16000, 2)
    monkeypatch.setattr(
        voice_assistant, "listen",
        lambda **_kwargs: ("Open calculator", audio),
    )
    security = SimpleNamespace(verify_speaker=lambda *_args: (False, 0.22))
    monkeypatch.setitem(sys.modules, "interface.voice_security", security)
    monkeypatch.setattr(voice_assistant, "SPEECH_RECOGNITION_MODE", "online")
    recognizer = MagicMock()
    monkeypatch.setattr(voice_assistant, "_recognizer", recognizer)

    assert voice_assistant.listen_for_verified_command() is None
    recognizer.recognize_google.assert_not_called()


def test_online_transcription_starts_only_after_local_speaker_acceptance(monkeypatch):
    audio = sr.AudioData(bytes(64000), 16000, 2)
    events = []
    monkeypatch.setattr(
        voice_assistant, "listen",
        lambda **_kwargs: ("ALFRED open calculator", audio),
    )
    security = SimpleNamespace(
        verify_speaker=lambda *_args: events.append("speaker-check") or (True, 0.93)
    )
    monkeypatch.setitem(sys.modules, "interface.voice_security", security)
    monkeypatch.setattr(voice_assistant, "SPEECH_RECOGNITION_MODE", "online")
    recognizer = MagicMock()

    def google_transcribe(*_args, **_kwargs):
        events.append("google-transcription")
        return "ALFRED open calculator"

    recognizer.recognize_google.side_effect = google_transcribe
    monkeypatch.setattr(voice_assistant, "_recognizer", recognizer)

    assert voice_assistant.listen_for_verified_command() == "open calculator"
    assert events == ["speaker-check", "google-transcription"]


def test_auto_mode_uses_local_command_when_online_transcription_fails(monkeypatch):
    audio = sr.AudioData(bytes(64000), 16000, 2)
    monkeypatch.setattr(
        voice_assistant, "listen",
        lambda **_kwargs: ("ALFRED open calculator", audio),
    )
    security = SimpleNamespace(verify_speaker=lambda *_args: (True, 0.90))
    monkeypatch.setitem(sys.modules, "interface.voice_security", security)
    monkeypatch.setattr(voice_assistant, "SPEECH_RECOGNITION_MODE", "auto")
    recognizer = MagicMock()
    recognizer.recognize_google.side_effect = sr.RequestError("network unavailable")
    monkeypatch.setattr(voice_assistant, "_recognizer", recognizer)

    assert voice_assistant.listen_for_verified_command() == "open calculator"


def test_verified_listener_checks_one_complete_command_recording(monkeypatch):
    audio = sr.AudioData(bytes(64000), 16000, 2)
    calls = []
    monkeypatch.setattr(
        voice_assistant, "listen",
        lambda **kwargs: calls.append(kwargs) or ("Open calculator", audio),
    )
    security = SimpleNamespace(verify_speaker=lambda sample: (sample is audio, 0.91))
    monkeypatch.setitem(sys.modules, "interface.voice_security", security)
    assert voice_assistant.listen_for_verified_command() == "Open calculator"
    assert len(calls) == 1
    assert calls[0]["local_only"] is True


def test_auto_mode_falls_back_to_offline_recognition_when_google_is_unavailable(monkeypatch):
    recognizer = MagicMock()
    recognizer.recognize_google.side_effect = sr.RequestError("offline")
    recognizer.listen.return_value = sr.AudioData(bytes(320), 16000, 2)
    monkeypatch.setattr(voice_assistant, "SPEECH_RECOGNITION_MODE", "auto")
    monkeypatch.setattr(voice_assistant, "_recognizer", recognizer)
    monkeypatch.setattr(voice_assistant, "_microphone_calibrated", True)
    monkeypatch.setattr(voice_assistant.sr, "Microphone", lambda **kwargs: FakeMicrophone())
    monkeypatch.setattr(voice_assistant, "_recognize_offline", lambda audio: "Offline words")
    monkeypatch.setattr(voice_assistant, "_boost_quiet_audio", lambda audio: audio)

    assert voice_assistant.listen() == "Offline words"
    recognizer.recognize_google.assert_called_once()


def test_verified_audio_return_uses_the_boosted_signal(monkeypatch):
    audio = sr.AudioData(bytes([244, 1]) * 160, 16000, 2)
    recognizer = MagicMock()
    recognizer.listen.return_value = audio
    monkeypatch.setattr(voice_assistant, "SPEECH_RECOGNITION_MODE", "offline")
    monkeypatch.setattr(voice_assistant, "_recognizer", recognizer)
    monkeypatch.setattr(voice_assistant, "_microphone_calibrated", True)
    monkeypatch.setattr(
        voice_assistant.sr, "Microphone", lambda **kwargs: FakeMicrophone()
    )
    monkeypatch.setattr(
        voice_assistant, "_recognize_offline", lambda _audio: "open calculator"
    )

    transcript, verification_audio = voice_assistant.listen(
        include_audio=True, local_only=True
    )

    assert transcript == "open calculator"
    assert verification_audio.get_raw_data() != audio.get_raw_data()


def test_offline_mode_never_sends_audio_to_google(monkeypatch):
    recognizer = MagicMock()
    recognizer.listen.return_value = sr.AudioData(bytes(320), 16000, 2)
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
                        lambda **kwargs: (_ for _ in ()).throw(voice_assistant.VoiceInputError("prepare model")))
    with pytest.raises(voice_assistant.VoiceInputError, match="prepare model"):
        voice_assistant.prepare_offline_recognition()

def test_offline_model_loader_uses_local_cache_and_cpu_int8_fallback(monkeypatch):
    calls = []

    class FakeWhisperModel:
        def __init__(self, model_name, **kwargs):
            calls.append((model_name, kwargs))
            if kwargs["device"] != "cpu":
                raise RuntimeError("GPU runtime unavailable")

    def no_cuda(_device):
        raise RuntimeError("CUDA libraries unavailable")

    monkeypatch.setitem(sys.modules, "faster_whisper",
                        SimpleNamespace(WhisperModel=FakeWhisperModel))
    monkeypatch.setitem(sys.modules, "ctranslate2",
                        SimpleNamespace(get_supported_compute_types=no_cuda))
    monkeypatch.setattr(voice_assistant, "OFFLINE_STT_DEVICE", "auto")
    monkeypatch.setattr(voice_assistant, "_offline_model", None)
    monkeypatch.setattr(voice_assistant, "_offline_model_device", None)
    monkeypatch.setattr(voice_assistant, "_offline_model_compute_type", None)

    voice_assistant._get_offline_speech_model()

    assert calls[-1][1]["device"] == "cpu"
    assert calls[-1][1]["compute_type"] == "int8"
    assert calls[-1][1]["local_files_only"] is True
    assert voice_assistant.offline_recognition_info()["device"] == "cpu"


def test_explicit_cuda_mode_reports_gpu_runtime_failure_without_silent_cpu_fallback(monkeypatch):
    class FakeWhisperModel:
        def __init__(self, model_name, **kwargs):
            raise RuntimeError("missing CUDA runtime")

    monkeypatch.setitem(sys.modules, "faster_whisper",
                        SimpleNamespace(WhisperModel=FakeWhisperModel))
    monkeypatch.setitem(sys.modules, "ctranslate2",
                        SimpleNamespace(get_supported_compute_types=lambda _device: {"float16"}))
    monkeypatch.setattr(voice_assistant, "OFFLINE_STT_DEVICE", "cuda")
    monkeypatch.setattr(voice_assistant, "_offline_model", None)

    with pytest.raises(voice_assistant.VoiceInputError, match="NVIDIA acceleration"):
        voice_assistant._get_offline_speech_model()


def test_offline_warmup_uses_cached_model_without_network(monkeypatch):
    calls = []

    class FakeModel:
        def transcribe(self, audio, **kwargs):
            calls.append(kwargs)
            return iter(()), SimpleNamespace(language="en", language_probability=1.0)

    monkeypatch.setattr(voice_assistant, "_offline_model", FakeModel())
    monkeypatch.setattr(voice_assistant, "_offline_model_device", "cpu")
    monkeypatch.setattr(voice_assistant, "_offline_model_compute_type", "int8")
    monkeypatch.setattr(voice_assistant, "SPEECH_RECOGNITION_MODE", "offline")
    monkeypatch.setitem(sys.modules, "numpy", SimpleNamespace(float32="float32", zeros=lambda *_a, **_k: [0.0] * 8000))

    info = voice_assistant.warmup_offline_recognition()

    assert info["device"] == "cpu"
    assert calls[0]["beam_size"] == 5
    assert calls[0]["vad_filter"] is True
    assert calls[0]["vad_parameters"]["threshold"] == 0.38
    assert calls[0]["vad_parameters"]["speech_pad_ms"] == 180
    assert calls[0]["without_timestamps"] is True


def test_prepare_offline_model_downloads_once_and_warms(monkeypatch):
    calls = []

    class FakeModel:
        def transcribe(self, audio, **kwargs):
            return iter(()), SimpleNamespace(language="en", language_probability=1.0)

    class FakeWhisperModel:
        def __new__(cls, model_name, **kwargs):
            calls.append((model_name, kwargs))
            return FakeModel()

    monkeypatch.setitem(sys.modules, "faster_whisper",
                        SimpleNamespace(WhisperModel=FakeWhisperModel))
    monkeypatch.setattr(voice_assistant, "OFFLINE_STT_DEVICE", "cpu")
    monkeypatch.setattr(voice_assistant, "_offline_model", None)
    monkeypatch.setitem(sys.modules, "numpy", SimpleNamespace(float32="float32", zeros=lambda *_a, **_k: [0.0] * 8000))

    assert voice_assistant.prepare_offline_recognition() == voice_assistant.OFFLINE_STT_MODEL_NAME
    assert calls[0][1]["local_files_only"] is False
    assert calls[0][1]["device"] == "cpu"


def test_offline_model_warmup_is_cached_for_repeated_voice_sessions(monkeypatch):
    calls = []

    class FakeModel:
        def transcribe(self, audio, **kwargs):
            calls.append(kwargs)
            return iter(()), SimpleNamespace(language="en", language_probability=1.0)

    monkeypatch.setattr(voice_assistant, "_offline_model", FakeModel())
    monkeypatch.setattr(voice_assistant, "_offline_model_device", "cpu")
    monkeypatch.setattr(voice_assistant, "_offline_model_compute_type", "int8")
    monkeypatch.setattr(voice_assistant, "_offline_model_warmed", False)
    monkeypatch.setattr(voice_assistant, "SPEECH_RECOGNITION_MODE", "offline")
    monkeypatch.setitem(
        sys.modules,
        "numpy",
        SimpleNamespace(float32="float32", zeros=lambda *_a, **_k: [0.0] * 8000),
    )

    first = voice_assistant.warmup_offline_recognition()
    second = voice_assistant.warmup_offline_recognition()

    assert first == second
    assert len(calls) == 1


def test_audio_inventory_separates_input_and_output_endpoints(monkeypatch):
    class FakeAudio:
        def get_device_count(self):
            return 3

        def get_device_info_by_index(self, index):
            devices = [
                {"name": "Speaker only", "maxInputChannels": 0, "maxOutputChannels": 2},
                {"name": "Microphone only", "maxInputChannels": 1, "maxOutputChannels": 0},
                {"name": "Duplex headset", "maxInputChannels": 1, "maxOutputChannels": 2},
            ]
            return devices[index]

        def get_default_input_device_info(self):
            return {"index": 1, "name": "Microphone only"}

        def get_default_output_device_info(self):
            return {"index": 0, "name": "Speaker only"}

        def terminate(self):
            pass

    fake_pyaudio = SimpleNamespace(PyAudio=FakeAudio)
    monkeypatch.setattr(
        voice_assistant.sr.Microphone,
        "get_pyaudio",
        staticmethod(lambda: fake_pyaudio),
    )

    inventory = voice_assistant._audio_device_inventory()

    assert [device["name"] for device in inventory["inputs"]] == [
        "Microphone only", "Duplex headset"
    ]
    assert [device["name"] for device in inventory["outputs"]] == [
        "Speaker only", "Duplex headset"
    ]
    assert inventory["default_input"]["index"] == 1
    assert inventory["default_output"]["index"] == 0


def test_speech_output_refreshes_engine_when_windows_default_speaker_changes(monkeypatch):
    first_engine = MagicMock()
    second_engine = MagicMock()
    first_engine.getProperty.return_value = []
    second_engine.getProperty.return_value = []
    second_engine.isBusy.side_effect = [True, False]
    engines = iter((first_engine, second_engine))
    speakers = iter(("Laptop speakers", "JBL Tune Beam 2"))
    clock = iter((0.0, 3.0))

    monkeypatch.setattr(
        voice_assistant.pyttsx3, "init", lambda **kwargs: next(engines)
    )
    monkeypatch.setattr(voice_assistant.os, "name", "posix")
    monkeypatch.setattr(
        voice_assistant, "default_speaker_name", lambda: next(speakers)
    )
    monkeypatch.setattr(
        voice_assistant.time, "monotonic", lambda: next(clock)
    )
    monkeypatch.setattr(
        voice_assistant, "_audio_device_inventory",
        lambda: {"inputs": [], "outputs": [], "default_input": None, "default_output": None},
    )
    monkeypatch.setattr(voice_assistant, "_speaker_device_candidates", lambda _inventory=None: [])

    worker = voice_assistant.SpeechOutput(startup_timeout=3)
    try:
        worker.speak("Audio output should follow Windows.")
    finally:
        worker.close()

    first_engine.stop.assert_called_once()
    second_engine.say.assert_called_once_with("Audio output should follow Windows.")
    second_engine.startLoop.assert_called_once_with(False)
    second_engine.endLoop.assert_called_once()





def test_speech_worker_logs_playback_without_logging_spoken_content(monkeypatch, caplog):
    import logging

    monkeypatch.setattr(voice_assistant, "default_speaker_name", lambda: "Test speaker")
    engine = MagicMock()
    engine.getProperty.side_effect = lambda name: [] if name == "voices" else None
    engine.isBusy.side_effect = [True, False]
    monkeypatch.setattr(
        voice_assistant, "_audio_device_inventory",
        lambda: {"inputs": [], "outputs": [], "default_input": None, "default_output": None},
    )
    monkeypatch.setattr(voice_assistant, "_speaker_device_candidates", lambda _inventory=None: [])
    monkeypatch.setattr(
        voice_assistant.pyttsx3, "init",
        lambda driverName=None: engine,
    )
    monkeypatch.setattr(voice_assistant.os, "name", "posix")

    with caplog.at_level(logging.INFO):
        worker = voice_assistant.SpeechOutput(startup_timeout=3)
        try:
            worker.speak("private spoken words")
        finally:
            worker.close()

    assert "Local speech engine ready" in caplog.text
    assert "Local speech playback started" in caplog.text
    assert "Local speech playback completed" in caplog.text
    assert "private spoken words" not in caplog.text
