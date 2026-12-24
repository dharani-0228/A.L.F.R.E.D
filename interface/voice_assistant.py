"""Offline-first microphone recognition and local speech output for ALFRED.

Offline mode (the default) uses faster-whisper on this computer. Optional auto
and online modes use Google's hosted recogniser. Speech synthesis always stays
local through the operating system's installed voices.
"""
from __future__ import annotations

import logging
import os
import queue
import re
import sys
import tempfile
import threading
import time
import wave
from array import array
from dataclasses import dataclass, field
from typing import Any

import pyttsx3
import speech_recognition as sr
from dotenv import load_dotenv
from pathlib import Path

from core.storage import configure_storage


_PROJECT_ROOT = Path(__file__).resolve().parent.parent
load_dotenv(_PROJECT_ROOT / ".env")

# Set model-cache and temporary-file locations before loading speech models.
configure_storage()


def _configured_microphone_index() -> int | None:
    """Use the selected Windows input device when the user configured one."""
    value = os.getenv("ALFRED_MICROPHONE_DEVICE_INDEX", "").strip()
    if not value:
        return None  # Let Windows choose its default recording device.
    try:
        return int(value)
    except ValueError:
        logging.getLogger(__name__).warning(
            "Ignoring invalid ALFRED_MICROPHONE_DEVICE_INDEX=%r", value
        )
        return None


MICROPHONE_DEVICE_INDEX = _configured_microphone_index()
# Prefer a device by stable name when explicitly configured; indexes can change.
MICROPHONE_DEVICE_NAME = os.getenv("ALFRED_MICROPHONE_DEVICE", "").strip()
SPEECH_LANGUAGE = os.getenv("ALFRED_SPEECH_LANGUAGE", "en-IN")
# Offline-first keeps microphone audio local and avoids network latency.
SPEECH_RECOGNITION_MODE = os.getenv("ALFRED_SPEECH_RECOGNITION", "offline").strip().casefold()
if SPEECH_RECOGNITION_MODE not in {"offline", "auto", "online"}:
    logging.getLogger(__name__).warning(
        "Unknown ALFRED_SPEECH_RECOGNITION=%r; using offline mode.",
        SPEECH_RECOGNITION_MODE,
    )
    SPEECH_RECOGNITION_MODE = "offline"
# Upgrade the old default automatically: small is more accurate for Indian English
# while remaining practical on the user's RTX-class GPU / 16 GB system.
_configured_stt_model = os.getenv("ALFRED_OFFLINE_STT_MODEL", "small").strip().casefold()
OFFLINE_STT_MODEL_NAME = "small" if _configured_stt_model in {"", "base"} else _configured_stt_model
OFFLINE_BEAM_SIZE = 5
OFFLINE_VAD_THRESHOLD = 0.38
OFFLINE_STT_DEVICE = os.getenv("ALFRED_OFFLINE_STT_DEVICE", "auto").strip().casefold()
# Generic endpoint labels used by Windows for Bluetooth and other headsets.
# No manufacturer or individual headset model is required.
HEADSET_AUDIO_KEYWORDS = (
    "bluetooth", "hands-free", "hands free", "handsfree", "ag audio",
    "wireless", "tws", "airpods", "buds",
)
HEADSET_MICROPHONE_KEYWORDS = ("headset", "earbuds", "earphone")
BLUETOOTH_MICROPHONE_KEYWORDS = HEADSET_AUDIO_KEYWORDS
WAKE_WORD = os.getenv("ALFRED_WAKE_WORD", "alfred").strip().casefold() or "alfred"
LISTEN_TIMEOUT = 3
PHRASE_TIME_LIMIT = 12
AMBIENT_CALIBRATION_SECONDS = 1.0
SPEECH_ENERGY_RATIO = 1.35
QUIET_AUDIO_TARGET_PEAK = 12000
QUIET_AUDIO_MAX_GAIN = 3.0
SPEECH_OUTPUT_TIMEOUT = 120

_recognizer = sr.Recognizer()
_recognizer.dynamic_energy_threshold = True
_recognizer.dynamic_energy_adjustment_damping = 0.10
_recognizer.dynamic_energy_ratio = SPEECH_ENERGY_RATIO
_recognizer.energy_threshold = 180
_recognizer.pause_threshold = 0.58
_recognizer.non_speaking_duration = 0.30
_recognizer.operation_timeout = 8

_microphone_calibrated = False
_last_microphone_device_index = object()
_microphone_lock = threading.Lock()
_offline_model = None
_offline_model_device = None
_offline_model_compute_type = None
_offline_model_lock = threading.Lock()
_offline_model_warmed = False
_offline_model_warmup_lock = threading.Lock()

_speech_output = None
_speech_output_lock = threading.Lock()
_last_voice_timings: dict[str, float | str] = {}


class VoiceInputError(RuntimeError):
    """Raised when microphone capture or speech recognition cannot complete."""


def _audio_device_inventory() -> dict[str, Any]:
    """Read a fresh snapshot of Windows audio endpoints.

    Device indexes are temporary PortAudio enumeration results. Never persist
    them between listening turns or assume an index still names the same device.
    """
    inventory: dict[str, Any] = {
        "inputs": [], "outputs": [], "default_input": None, "default_output": None,
    }
    audio = None
    try:
        pyaudio = sr.Microphone.get_pyaudio()
        audio = pyaudio.PyAudio()
        for index in range(audio.get_device_count()):
            info = audio.get_device_info_by_index(index)
            name = str(info.get("name", "")).strip()
            input_channels = int(info.get("maxInputChannels", 0) or 0)
            output_channels = int(info.get("maxOutputChannels", 0) or 0)
            if input_channels > 0:
                inventory["inputs"].append({
                    "index": index, "name": name, "channels": input_channels,
                    "sample_rate": float(info.get("defaultSampleRate", 0) or 0),
                })
            if output_channels > 0:
                inventory["outputs"].append({
                    "index": index, "name": name, "channels": output_channels,
                    "sample_rate": float(info.get("defaultSampleRate", 0) or 0),
                })

        for key, getter_name in (
            ("default_input", "get_default_input_device_info"),
            ("default_output", "get_default_output_device_info"),
        ):
            try:
                info = getattr(audio, getter_name)()
                inventory[key] = {
                    "index": int(info["index"]),
                    "name": str(info.get("name", "")).strip(),
                }
            except (AttributeError, OSError, KeyError, TypeError, ValueError):
                inventory[key] = None
    except Exception:
        logging.getLogger(__name__).debug(
            "Could not enumerate Windows audio endpoints; Windows defaults will be tried.",
            exc_info=True,
        )
    finally:
        if audio is not None:
            try:
                audio.terminate()
            except Exception:
                logging.getLogger(__name__).debug("Audio inventory cleanup failed.", exc_info=True)
    return inventory


def _available_input_devices() -> list[tuple[int, str]]:
    """Return only devices that PortAudio reports as real recording inputs."""
    return [
        (device["index"], device["name"])
        for device in _audio_device_inventory()["inputs"]
    ]


def list_microphones() -> list[tuple[int, str]]:
    """List currently available recording endpoints."""
    return _available_input_devices()


def list_speakers() -> list[tuple[int, str]]:
    """List currently available playback endpoints."""
    return [
        (device["index"], device["name"])
        for device in _audio_device_inventory()["outputs"]
    ]


def _device_identity_tokens(name: str) -> set[str]:
    """Extract model/vendor words while discarding generic endpoint labels."""
    ignored = {
        "audio", "device", "headset", "headphones", "headphone", "hands",
        "free", "handsfree", "bluetooth", "microphone", "mic", "speaker",
        "speakers", "stereo", "mono", "default", "input", "output", "ag",
        "array", "realtek", "usb", "communications", "communication",
    }
    return {
        token for token in re.findall(r"[a-z0-9]+", str(name).casefold())
        if len(token) > 1 and token not in ignored
    }


def _is_headset_audio_device(name: str) -> bool:
    lowered = str(name).casefold()
    return any(keyword in lowered for keyword in HEADSET_AUDIO_KEYWORDS)


def _same_headset(input_name: str, output_name: str) -> bool:
    """Pair differently labelled input/output endpoints for the same headset."""
    left = _device_identity_tokens(input_name)
    right = _device_identity_tokens(output_name)
    return bool(left and right and left.intersection(right))


def _microphone_device_candidates(
    inventory: dict[str, Any] | None = None,
) -> list[int | None]:
    """Prefer any connected headset mic, then the Windows/laptop microphone.

    PortAudio indexes are temporary. Refresh the inventory before every capture
    and validate all configured preferences against the current device list.
    """
    inventory = inventory or _audio_device_inventory()
    inputs = inventory.get("inputs", [])
    outputs = inventory.get("outputs", [])
    valid_by_index = {
        int(device["index"]): device
        for device in inputs
        if int(device.get("channels", 0)) > 0
    }
    ordered: list[int | None] = []

    def add(index: int | None) -> None:
        if index is not None and index in valid_by_index and index not in ordered:
            ordered.append(index)

    headset_outputs = [
        device for device in outputs if _is_headset_audio_device(device.get("name", ""))
    ]
    headset_inputs = [
        device for device in inputs
        if int(device.get("channels", 0)) > 0
        and (
            _is_headset_audio_device(device.get("name", ""))
            or any(
                keyword in device.get("name", "").casefold()
                for keyword in HEADSET_MICROPHONE_KEYWORDS
            )
            or any(
                _same_headset(device.get("name", ""), output.get("name", ""))
                for output in headset_outputs
            )
        )
    ]
    # An attached headset takes priority even when Windows still marks the
    # built-in laptop microphone as its default input.
    for device in headset_inputs:
        add(int(device["index"]))

    # Keep the explicit stable-name/index settings as fallbacks, not as a
    # reason to ignore a different Bluetooth headset that is currently active.
    if MICROPHONE_DEVICE_NAME:
        matching = [
            device for device in inputs
            if MICROPHONE_DEVICE_NAME.casefold() in device["name"].casefold()
        ]
        for device in matching:
            add(int(device["index"]))
        if not matching:
            logging.getLogger(__name__).warning(
                "Configured microphone name %r is not currently available.",
                MICROPHONE_DEVICE_NAME,
            )

    if MICROPHONE_DEVICE_INDEX is not None:
        if MICROPHONE_DEVICE_INDEX in valid_by_index:
            add(MICROPHONE_DEVICE_INDEX)
        else:
            logging.getLogger(__name__).warning(
                "Configured microphone index %s is unavailable or has no input channels.",
                MICROPHONE_DEVICE_INDEX,
            )

    default_input = inventory.get("default_input")
    if default_input:
        add(default_input.get("index"))

    # Remaining valid inputs are fallback devices. Windows' default is normally
    # the built-in laptop microphone when no Bluetooth headset is connected.
    for device in inputs:
        add(int(device["index"]))

    # None asks SpeechRecognition/Windows to use its system default only when
    # PortAudio could not enumerate a usable recording endpoint.
    return ordered or [None]


def _speaker_device_candidates(
    inventory: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """Order TWS/headset outputs before the laptop speakers."""
    inventory = inventory or _audio_device_inventory()
    outputs = inventory.get("outputs", [])
    inputs = inventory.get("inputs", [])
    default_output = inventory.get("default_output")
    selected_input_index = _microphone_device_candidates(inventory)[0]
    selected_input = next(
        (device for device in inputs if device.get("index") == selected_input_index),
        None,
    )
    selected_input_name = selected_input.get("name", "") if selected_input else ""

    headset_outputs = [
        device for device in outputs
        if _is_headset_audio_device(device.get("name", ""))
        or (
            selected_input_name
            and _same_headset(selected_input_name, device.get("name", ""))
        )
    ]
    paired_outputs = [
        device for device in headset_outputs
        if selected_input_name and _same_headset(
            selected_input_name, device.get("name", "")
        )
    ]
    ordered: list[dict[str, Any]] = []

    def add(device: dict[str, Any] | None) -> None:
        if device and all(
            existing.get("index") != device.get("index") for existing in ordered
        ):
            ordered.append(device)

    # Use the headset paired with the selected microphone first. Then another
    # valid headset output, and finally Windows' current default/laptop speaker.
    for device in paired_outputs:
        add(device)
    for device in headset_outputs:
        add(device)
    if default_output:
        add(next(
            (device for device in outputs
             if device.get("index") == default_output.get("index")),
            None,
        ))
    for device in outputs:
        add(device)
    return ordered


def select_microphone_device() -> int | None:
    """Select a connected headset microphone, or the laptop/default mic."""
    return _microphone_device_candidates()[0]


def select_speaker_device() -> dict[str, Any] | None:
    """Select a connected headset speaker, falling back to Windows default."""
    candidates = _speaker_device_candidates()
    return candidates[0] if candidates else None


def default_speaker_name() -> str | None:
    """Return the output ALFRED should use (headset first, then Windows default)."""
    selected = select_speaker_device()
    return selected.get("name") if selected else None


def audio_device_status() -> dict[str, Any]:
    """Return current audio endpoints and the devices ALFRED will select."""
    inventory = _audio_device_inventory()
    microphone_candidates = _microphone_device_candidates(inventory)
    selected_index = microphone_candidates[0]
    selected_input = next(
        (device for device in inventory["inputs"] if device["index"] == selected_index),
        None,
    )
    speaker_candidates = _speaker_device_candidates(inventory)
    return {
        "microphones": inventory["inputs"],
        "speakers": inventory["outputs"],
        "default_microphone": inventory["default_input"],
        "default_speaker": inventory["default_output"],
        "selected_microphone": selected_input,
        "selected_speaker": speaker_candidates[0] if speaker_candidates else None,
    }


def calibrate_microphone() -> dict[str, Any]:
    """Calibrate the selected input before ALFRED announces that it is listening."""
    global _microphone_calibrated, _last_microphone_device_index

    inventory = _audio_device_inventory()
    candidates = _microphone_device_candidates(inventory)
    last_error: Exception | None = None

    with _microphone_lock:
        for device_index in candidates:
            if device_index != _last_microphone_device_index:
                _microphone_calibrated = False
            try:
                with sr.Microphone(device_index=device_index) as source:
                    _recognizer.adjust_for_ambient_noise(
                        source, duration=AMBIENT_CALIBRATION_SECONDS
                    )
                    measured = getattr(_recognizer, "energy_threshold", 100)
                    if isinstance(measured, (int, float)):
                        _recognizer.energy_threshold = min(900, max(100, measured))
                _microphone_calibrated = True
                _last_microphone_device_index = device_index
                device_name = next(
                    (item["name"] for item in inventory["inputs"]
                     if item["index"] == device_index),
                    "Windows default microphone",
                )
                logging.getLogger(__name__).info(
                    "Microphone pre-calibrated (device=%s, energy_threshold=%.1f).",
                    device_name,
                    float(getattr(_recognizer, "energy_threshold", 100)),
                )
                return {
                    "device_index": device_index,
                    "device_name": device_name,
                    "energy_threshold": float(
                        getattr(_recognizer, "energy_threshold", 100)
                    ),
                }
            except (OSError, AttributeError, AssertionError, TypeError, ValueError) as exc:
                last_error = exc
                _microphone_calibrated = False
                logging.getLogger(__name__).warning(
                    "Could not calibrate microphone %s; trying the next input.",
                    device_index if device_index is not None else "Windows default",
                    exc_info=True,
                )

    raise VoiceInputError(
        "ALFRED could not calibrate an available microphone. Check Windows Sound > Input "
        "and reconnect your microphone or headset."
    ) from last_error


def _capture_audio(
    timeout: float,
    phrase_time_limit: float,
    *,
    feedback: bool,
):
    """Capture from the preferred endpoint, falling back only on device faults."""
    global _microphone_calibrated, _last_microphone_device_index

    inventory = _audio_device_inventory()
    candidates = _microphone_device_candidates(inventory)
    last_error: Exception | None = None

    with _microphone_lock:
        for device_index in candidates:
            if device_index != _last_microphone_device_index:
                _microphone_calibrated = False
            try:
                with sr.Microphone(device_index=device_index) as source:
                    if feedback:
                        print("ALFRED: Listening... Speak now.")
                    if not _microphone_calibrated:
                        _recognizer.adjust_for_ambient_noise(
                            source, duration=AMBIENT_CALIBRATION_SECONDS
                        )
                        calibrated_threshold = getattr(_recognizer, "energy_threshold", 100)
                        if isinstance(calibrated_threshold, (int, float)):
                            # Avoid a noisy one-second sample setting an unusably
                            # high threshold, while retaining dynamic adaptation.
                            _recognizer.energy_threshold = min(
                                900, max(100, calibrated_threshold)
                            )
                        logging.getLogger(__name__).info(
                            "Microphone calibrated (device=%s, energy_threshold=%.1f).",
                            device_index if device_index is not None else "Windows default",
                            float(getattr(_recognizer, "energy_threshold", 100)),
                        )
                        _microphone_calibrated = True
                    audio = _recognizer.listen(
                        source, timeout=timeout, phrase_time_limit=phrase_time_limit
                    )
                if device_index != _last_microphone_device_index:
                    device_name = next(
                        (device["name"] for device in inventory["inputs"]
                         if device["index"] == device_index),
                        "Windows default",
                    )
                    logging.getLogger(__name__).info(
                        "Voice input switched to microphone: %s", device_name
                    )
                _last_microphone_device_index = device_index
                return audio
            except sr.WaitTimeoutError:
                # The endpoint opened successfully; silence is not a device fault.
                raise
            except (OSError, AttributeError, AssertionError, TypeError, ValueError) as exc:
                last_error = exc
                _microphone_calibrated = False
                logging.getLogger(__name__).warning(
                    "Could not capture from microphone %s; trying the next valid input.",
                    device_index if device_index is not None else "Windows default",
                    exc_info=True,
                )

    raise VoiceInputError(
        "ALFRED could not open any available microphone. Check Windows Sound > Input, "
        "make sure the device is connected, and confirm that desktop microphone access "
        "is enabled. ALFRED checked the Windows default and other valid input devices."
    ) from last_error


def _boost_quiet_audio(audio):
    """Gently raise low-amplitude captured speech without clipping loud audio.

    This cannot remove background noise, but it helps when the selected mic
    records a clear voice at a low digital level.
    """
    if not isinstance(audio, sr.AudioData):
        return audio
    try:
        raw = audio.get_raw_data(convert_width=2)
        samples = array("h")
        samples.frombytes(raw)
        if sys.byteorder == "big":
            samples.byteswap()
        peak = max((abs(sample) for sample in samples), default=0)
        if peak < 400 or peak >= QUIET_AUDIO_TARGET_PEAK:
            return audio
        gain = min(QUIET_AUDIO_MAX_GAIN, QUIET_AUDIO_TARGET_PEAK / peak)
        boosted = array("h", (
            max(-32768, min(32767, round(sample * gain)))
            for sample in samples
        ))
        if sys.byteorder == "big":
            boosted.byteswap()
        return sr.AudioData(boosted.tobytes(), audio.sample_rate, 2)
    except (AttributeError, TypeError, ValueError, OverflowError):
        logging.getLogger(__name__).debug(
            "Could not apply quiet-audio gain; using original recording", exc_info=True
        )
        return audio


def _resample_pcm(raw: bytes, channels: int, source_rate: int, target_rate: int) -> bytes:
    """Resample PCM WAV frames to the selected endpoint's preferred rate."""
    if source_rate == target_rate or source_rate <= 0 or target_rate <= 0:
        return raw
    try:
        import numpy as np
        values = np.frombuffer(raw, dtype=np.int16)
        if channels > 1:
            values = values.reshape(-1, channels)
        source_count = values.shape[0]
        target_count = max(1, round(source_count * target_rate / source_rate))
        source_positions = np.arange(source_count, dtype=np.float32)
        target_positions = np.linspace(0, max(0, source_count - 1), target_count)
        if channels > 1:
            converted = np.column_stack([
                np.interp(target_positions, source_positions, values[:, channel])
                for channel in range(channels)
            ])
        else:
            converted = np.interp(target_positions, source_positions, values)
        return np.clip(converted, -32768, 32767).astype(np.int16).tobytes()
    except (ImportError, ValueError, TypeError):
        logging.getLogger(__name__).debug(
            "Audio resampling unavailable; keeping the generated speech sample rate.",
            exc_info=True,
        )
        return raw


def _play_wave_file_on_device(
    path: Path,
    device: dict[str, Any],
    interrupt_event: threading.Event | None = None,
) -> None:
    """Play local speech through a specific output, adapting to TWS audio formats."""
    pyaudio = sr.Microphone.get_pyaudio()
    player = pyaudio.PyAudio()
    stream = None
    try:
        with wave.open(str(path), "rb") as wav:
            channels = wav.getnchannels()
            width = wav.getsampwidth()
            source_rate = wav.getframerate()
            target_rate = int(round(device.get("sample_rate") or source_rate))
            raw = wav.readframes(wav.getnframes())
        if width != 2:
            raise RuntimeError("The local speech engine produced an unsupported WAV format.")

        # Bluetooth hands-free output can be mono while A2DP output is stereo.
        target_channels = min(channels, int(device.get("channels") or channels))
        if channels != target_channels:
            try:
                import numpy as np

                frames = np.frombuffer(raw, dtype=np.int16).reshape(-1, channels)
                if target_channels == 1:
                    adapted = frames.astype(np.int32).mean(axis=1)
                    raw = np.clip(adapted, -32768, 32767).astype(np.int16).tobytes()
                else:
                    raw = np.repeat(frames, target_channels, axis=1).astype(
                        np.int16
                    ).tobytes()
                channels = target_channels
            except (ImportError, ValueError, TypeError) as error:
                raise RuntimeError(
                    "The selected headset requires unsupported audio channel conversion."
                ) from error

        raw = _resample_pcm(raw, channels, source_rate, target_rate)
        stream = player.open(
            format=player.get_format_from_width(width),
            channels=channels,
            rate=target_rate,
            output=True,
            output_device_index=int(device["index"]),
        )
        chunk_bytes = 8192
        for offset in range(0, len(raw), chunk_bytes):
            if interrupt_event is not None and interrupt_event.is_set():
                break
            stream.write(raw[offset:offset + chunk_bytes])
    finally:
        try:
            if stream is not None:
                try:
                    stream.stop_stream()
                finally:
                    stream.close()
        finally:
            player.terminate()


def _speak_engine_interruptibly(
    engine,
    text: str,
    interrupt_event: threading.Event | None = None,
) -> bool:
    """Run pyttsx3's event loop on its owning COM thread and allow barge-in."""
    engine.say(text)
    if interrupt_event is not None and interrupt_event.is_set():
        engine.stop()
        return True

    # Pump SAPI events on the engine's own thread. This keeps COM thread-safe
    # while checking for a user interruption between short event-loop ticks.
    engine.startLoop(False)
    interrupted = False
    try:
        while engine.isBusy():
            if interrupt_event is not None and interrupt_event.is_set():
                interrupted = True
                engine.stop()
                break
            engine.iterate()
            time.sleep(0.01)
    finally:
        try:
            engine.endLoop()
        except RuntimeError:
            logging.getLogger(__name__).debug(
                "Speech event loop was already stopped.", exc_info=True
            )
    return interrupted


def _speak_using_selected_output(
    engine,
    text: str,
    interrupt_event: threading.Event | None = None,
) -> bool:
    """Speak through the selected local output and stop promptly on barge-in."""
    inventory = _audio_device_inventory()
    selected = _speaker_device_candidates(inventory)
    if not selected:
        return _speak_engine_interruptibly(engine, text, interrupt_event)

    chosen = selected[0]
    default_output = inventory.get("default_output") or {}
    chosen_index = chosen.get("index")
    if chosen_index is None or chosen_index == default_output.get("index"):
        return _speak_engine_interruptibly(engine, text, interrupt_event)

    try:
        with tempfile.TemporaryDirectory(prefix="alfred-speech-") as folder:
            wav_path = Path(folder) / "reply.wav"
            engine.save_to_file(text, str(wav_path))
            engine.runAndWait()
            if interrupt_event is not None and interrupt_event.is_set():
                return True
            if not wav_path.is_file() or wav_path.stat().st_size < 44:
                raise RuntimeError("The speech engine did not create an audio file.")
            _play_wave_file_on_device(wav_path, chosen, interrupt_event)
            return bool(interrupt_event is not None and interrupt_event.is_set())
    except Exception as error:
        logging.getLogger(__name__).warning(
            "Direct headset playback failed; falling back to the Windows default speaker (%s).",
            type(error).__name__,
            exc_info=True,
        )
        try:
            engine.stop()
        except Exception:
            pass
        _speak_engine_interruptibly(engine, text, interrupt_event)


@dataclass
class _SpeechJob:
    text: str
    completed: threading.Event
    error: Exception | None = None
    cancelled: threading.Event = field(default_factory=threading.Event)


def reset_microphone_calibration() -> None:
    """Calibrate again after changing the default microphone or room."""
    global _microphone_calibrated
    with _microphone_lock:
        _microphone_calibrated = False



def _get_offline_speech_model(*, allow_download: bool = False):
    """Return one cached Whisper model, preferring a working NVIDIA GPU.

    Normal voice mode is strictly local: it never downloads model files.
    Run the explicit preparation command once while online to populate the
    Hugging Face model cache. Device='auto' falls back to CPU int8 if CUDA or
    its required libraries are unavailable.
    """
    global _offline_model, _offline_model_device, _offline_model_compute_type

    with _offline_model_lock:
        if _offline_model is not None:
            return _offline_model

        try:
            from faster_whisper import WhisperModel
        except ImportError as exc:
            raise VoiceInputError(
                "Offline voice support is not installed. Run "
                "'python -m pip install -r requirements-voice.txt'."
            ) from exc

        requested_device = OFFLINE_STT_DEVICE
        if requested_device not in {"auto", "cuda", "cpu"}:
            logging.getLogger(__name__).warning(
                "Unknown ALFRED_OFFLINE_STT_DEVICE=%r; using auto.",
                requested_device,
            )
            requested_device = "auto"

        local_only = not allow_download

        def create_model(device: str, compute_type: str):
            return WhisperModel(
                OFFLINE_STT_MODEL_NAME,
                device=device,
                compute_type=compute_type,
                cpu_threads=max(1, min(4, (os.cpu_count() or 4) // 2)),
                num_workers=1,
                local_files_only=local_only,
            )

        if requested_device in {"auto", "cuda"}:
            try:
                import ctranslate2

                supported = ctranslate2.get_supported_compute_types("cuda")
                preferred = next(
                    (
                        kind for kind in ("float16", "int8_float16", "int8")
                        if kind in supported
                    ),
                    None,
                )
                if preferred is None:
                    raise RuntimeError(
                        "CUDA is available but CTranslate2 reports no supported "
                        "GPU compute type."
                    )
                _offline_model = create_model("cuda", preferred)
                _offline_model_device = "cuda"
                _offline_model_compute_type = preferred
                logging.getLogger(__name__).info(
                    "Offline speech model loaded on NVIDIA GPU (%s).", preferred
                )
                return _offline_model
            except Exception as exc:
                if requested_device == "cuda":
                    raise VoiceInputError(
                        "NVIDIA acceleration was requested but could not start. "
                        "Install CUDA 12 cuBLAS and cuDNN 9, or set "
                        "ALFRED_OFFLINE_STT_DEVICE=auto to allow CPU fallback. "
                        f"Details: {exc}"
                    ) from exc
                logging.getLogger(__name__).warning(
                    "Offline speech GPU unavailable; falling back to CPU int8: %s",
                    exc,
                )

        try:
            _offline_model = create_model("cpu", "int8")
            _offline_model_device = "cpu"
            _offline_model_compute_type = "int8"
            logging.getLogger(__name__).info(
                "Offline speech model loaded on CPU (int8)."
            )
            return _offline_model
        except Exception as exc:
            logging.getLogger(__name__).exception(
                "Could not load the local Whisper speech model."
            )
            if local_only:
                raise VoiceInputError(
                    "The offline speech model is not cached on this computer. "
                    "Connect once and run 'python voice_test.py --prepare-offline', "
                    "then ALFRED will work without internet. "
                    f"Details: {exc}"
                ) from exc
            raise VoiceInputError(
                "Could not download or initialise the offline speech model. "
                "Check the internet connection, free disk space, and Python "
                f"installation. Details: {exc}"
            ) from exc


def offline_recognition_info() -> dict[str, str]:
    """Return the selected offline model and its loaded execution device."""
    return {
        "model": OFFLINE_STT_MODEL_NAME,
        "device": _offline_model_device or "not loaded",
        "compute_type": _offline_model_compute_type or "not loaded",
        "mode": SPEECH_RECOGNITION_MODE,
    }


def _warmup_cached_offline_model() -> dict[str, str]:
    """Run one tiny local inference so the first real phrase avoids cold-start cost."""
    global _offline_model_warmed
    with _offline_model_warmup_lock:
        if _offline_model_warmed:
            return offline_recognition_info()

        model = _get_offline_speech_model(allow_download=False)
        try:
            import numpy as np
            silence = np.zeros(8000, dtype=np.float32)
            segments, _info = model.transcribe(
                silence,
                language=None if SPEECH_LANGUAGE.casefold() == "auto"
                else SPEECH_LANGUAGE.split("-", 1)[0].casefold(),
                beam_size=OFFLINE_BEAM_SIZE,
                temperature=0.0,
                condition_on_previous_text=False,
                initial_prompt=(
                    "Transcribe the spoken Indian English exactly. Preserve "
                    "application names, commands, file names and technical terms. "
                    "Do not add words that were not spoken."
                ),
                vad_filter=True,
                vad_parameters={
                    "threshold": OFFLINE_VAD_THRESHOLD,
                    "min_speech_duration_ms": 120,
                    "min_silence_duration_ms": 420,
                    "speech_pad_ms": 180,
                },
                without_timestamps=True,
            )
            # Transcription is lazy; consume the iterator to prime the model.
            list(segments)
        except Exception as exc:
            _offline_model_warmed = False
            raise VoiceInputError(
                f"The local Whisper model loaded but failed its warm-up check: {exc}"
            ) from exc

        _offline_model_warmed = True
        logging.getLogger(__name__).info(
            "Offline speech model ready: %s on %s (%s).",
            OFFLINE_STT_MODEL_NAME,
            _offline_model_device,
            _offline_model_compute_type,
        )
        return offline_recognition_info()


def warmup_offline_recognition() -> dict[str, str]:
    """Load local Whisper even in online mode; speaker checks happen before cloud STT."""
    return _warmup_cached_offline_model()


def prepare_offline_recognition() -> str:
    """Download and warm the configured offline model while internet is available."""
    _get_offline_speech_model(allow_download=True)
    _warmup_cached_offline_model()
    return OFFLINE_STT_MODEL_NAME


def _recognize_offline(audio) -> str:
    """Transcribe a captured phrase locally with low-latency Whisper settings."""
    started = time.perf_counter()
    try:
        import numpy as np
        model = _get_offline_speech_model(allow_download=False)
        raw_audio = audio.get_raw_data(convert_rate=16000, convert_width=2)
        if not raw_audio:
            raise VoiceInputError("The microphone returned an empty recording.")
        samples = np.frombuffer(raw_audio, dtype=np.int16).astype(np.float32)
        samples *= (1.0 / 32768.0)
        configured_language = SPEECH_LANGUAGE.casefold()
        language = (
            None if configured_language == "auto"
            else configured_language.split("-", 1)[0]
        )
        segments, info = model.transcribe(
            samples,
            language=language,
            beam_size=1,
            best_of=1,
            temperature=0.0,
            condition_on_previous_text=False,
            vad_filter=True,
            vad_parameters={
                "threshold": 0.5,
                "min_speech_duration_ms": 150,
                "min_silence_duration_ms": 300,
            },
            without_timestamps=True,
            word_timestamps=False,
        )
        # faster-whisper executes lazily; consume all segments before timing ends.
        recognised = " ".join(segment.text.strip() for segment in segments).strip()
        logging.getLogger(__name__).info(
            "Offline transcription completed in %.2fs; language=%s (%.2f).",
            time.perf_counter() - started,
            getattr(info, "language", "unknown"),
            getattr(info, "language_probability", 0.0),
        )
        return recognised
    except VoiceInputError:
        raise
    except Exception as exc:
        logging.getLogger(__name__).exception("Offline transcription failed.")
        raise VoiceInputError(
            f"Offline speech recognition failed: {exc}"
        ) from exc


def listen(
    timeout: float = LISTEN_TIMEOUT,
    phrase_time_limit: float = PHRASE_TIME_LIMIT,
    *,
    feedback: bool = True,
    include_audio: bool = False,
    local_only: bool = False,
) -> str | tuple[str, Any]:
    """Capture one spoken phrase and convert it to text.

    Dynamic energy adjustment remains enabled between phrases. The first
    capture samples the room for a little longer to improve noise calibration.
    """
    global _microphone_calibrated, _last_microphone_device_index

    capture_started = time.perf_counter()
    try:
        audio = _capture_audio(timeout, phrase_time_limit, feedback=feedback)
    except sr.WaitTimeoutError as exc:
        raise VoiceInputError("I didn't hear anything. Please try again.") from exc

    capture_seconds = time.perf_counter() - capture_started
    recognition_started = time.perf_counter()
    boosted_audio = _boost_quiet_audio(audio)
    recognition_method = "online_google"
    try:
        if local_only or SPEECH_RECOGNITION_MODE == "offline":
            recognition_method = "offline_whisper"
            recognised_text = _recognize_offline(boosted_audio)
        elif SPEECH_RECOGNITION_MODE == "online":
            recognised_text = _recognizer.recognize_google(
                boosted_audio, language=SPEECH_LANGUAGE
            )
        else:
            try:
                recognised_text = _recognizer.recognize_google(
                    boosted_audio, language=SPEECH_LANGUAGE
                )
            except sr.RequestError:
                recognition_method = "offline_whisper_fallback"
                logging.getLogger(__name__).warning(
                    "Online speech recognition unavailable; switching to offline Whisper."
                )
                recognised_text = _recognize_offline(boosted_audio)
    except sr.UnknownValueError as exc:
        raise VoiceInputError(
            "I heard audio but couldn't make out the words. Please speak a little "
            "closer to the microphone and try again."
        ) from exc
    except sr.RequestError as exc:
        raise VoiceInputError(
            "Online speech recognition is unavailable. Check your internet connection "
            "or set ALFRED_SPEECH_RECOGNITION=offline after preparing the offline model."
        ) from exc

    recognition_seconds = time.perf_counter() - recognition_started
    logging.getLogger(__name__).info(
        "Voice input timings: capture=%.2fs, recognition=%s:%.2fs",
        capture_seconds,
        recognition_method,
        recognition_seconds,
    )

    recognised_text = recognised_text.strip()
    if not recognised_text:
        raise VoiceInputError("I couldn't detect any words in that recording. Please try again.")

    recording_seconds = len(audio.frame_data) / max(
        1, audio.sample_rate * audio.sample_width
    )
    global _last_voice_timings
    _last_voice_timings = {
        "method": recognition_method,
        "recording_seconds": recording_seconds,
        "capture_seconds": capture_seconds,
        "recognition_seconds": recognition_seconds,
    }

    if feedback:
        print(f"YOU (voice): {recognised_text}")
    # Speaker verification receives the same gently boosted signal used by
    # transcription, so a quiet but clear microphone sample is not rejected
    # solely because its original digital level was low.
    return (recognised_text, boosted_audio) if include_audio else recognised_text


def extract_wake_command(transcript: str, wake_word: str = WAKE_WORD) -> str | None:
    """Return command text only when the transcript begins with ALFRED's wake word."""
    text = str(transcript or "").strip()
    word = str(wake_word or "alfred").strip()
    if not text or not word:
        return None
    pattern = re.compile(
        r"^(?:hey\s+)?" + re.escape(word) + r"(?:\b|(?=[,.:;!?]))",
        flags=re.IGNORECASE,
    )
    match = pattern.match(text)
    if not match:
        return None
    return text[match.end():].lstrip(" \t,.:;!?-").strip()


def combine_audio_segments(*segments):
    """Join wake-word and command clips into one local-only verification sample."""
    usable = [segment for segment in segments if isinstance(segment, sr.AudioData)]
    if not usable:
        raise ValueError("No microphone audio is available for speaker verification.")
    if len(usable) == 1:
        return usable[0]
    parts = []
    for segment in usable:
        parts.append(segment.get_raw_data(convert_rate=16000, convert_width=2))
        parts.append(bytes(1600 * 2))  # 100 ms silence between clips.
    return sr.AudioData(b"".join(parts[:-1]), 16000, 2)


def record_voice_sample(
    timeout: float = 12,
    phrase_time_limit: float = 8,
    *,
    feedback: bool = True,
):
    """Record one raw sample for local enrollment; do not transcribe or save it."""
    return _capture_audio(timeout, phrase_time_limit, feedback=feedback)


def voice_profile_is_ready() -> bool:
    """Return whether the local speaker model and enrolled profile are available."""
    from interface.voice_security import voice_profile_is_ready as profile_ready

    return profile_ready()


def warmup_verified_voice() -> dict[str, Any]:
    """Load local transcription and speaker models before hands-free listening starts."""
    from interface.voice_security import warmup_speaker_verification

    if not voice_profile_is_ready():
        raise VoiceInputError(
            "Your voice is not enrolled yet. Run "
            "'python voice_test.py --enroll-voice' from the ALFRED folder."
        )
    model_info = warmup_offline_recognition()
    warmup_speaker_verification()
    # Calibrate in the preparation phase, before the orb reports LISTENING.
    # This prevents the first spoken command from being mistaken for room noise.
    microphone_info = calibrate_microphone()
    model_info["microphone"] = microphone_info["device_name"]
    return model_info


def listen_for_verified_command(
    timeout: float = LISTEN_TIMEOUT,
    phrase_time_limit: float = PHRASE_TIME_LIMIT,
    *,
    feedback: bool = False,
) -> str | None:
    """Accept commands only from the locally enrolled speaker; no wake word required.

    Every phrase is transcribed locally and speaker-checked before optional
    online transcription is allowed.
    """
    from interface.voice_security import verify_speaker

    phrase, audio = listen(
        timeout=timeout,
        phrase_time_limit=phrase_time_limit,
        feedback=feedback,
        include_audio=True,
        local_only=True,
    )
    command = phrase.strip()
    if not command:
        return None

    # The assistant name is optional; strip it only when naturally included.
    wake_command = extract_wake_command(command)
    if wake_command is not None:
        command = wake_command
    if not command:
        return None

    try:
        accepted, score = verify_speaker(audio)
        if not accepted:
            logging.getLogger(__name__).info(
                "Rejected voice command because speaker verification did not match "
                "(similarity=%.3f).",
                score,
            )
            return None
    except Exception as error:
        logging.getLogger(__name__).warning(
            "Local speaker verification failed closed (%s).",
            type(error).__name__,
            exc_info=True,
        )
        return None

    # Optional online transcription starts only after local speaker acceptance.
    if SPEECH_RECOGNITION_MODE in {"auto", "online"}:
        transcription_started = time.perf_counter()
        try:
            cloud_transcript = _recognizer.recognize_google(
                audio, language=SPEECH_LANGUAGE
            ).strip()
        except (sr.RequestError, sr.UnknownValueError) as error:
            if SPEECH_RECOGNITION_MODE == "online":
                raise VoiceInputError(
                    "Online command transcription is unavailable. Check the connection "
                    "or switch ALFRED_SPEECH_RECOGNITION to offline or auto."
                ) from error
            logging.getLogger(__name__).warning(
                "Verified command used local transcription because online recognition failed."
            )
            cloud_transcript = ""

        if cloud_transcript:
            online_command = extract_wake_command(cloud_transcript)
            command = online_command if online_command is not None else cloud_transcript
            command = command.strip()
        elif SPEECH_RECOGNITION_MODE == "auto":
            logging.getLogger(__name__).info(
                "Using locally recognised command after online transcription returned no text."
            )

        logging.getLogger(__name__).info(
            "Verified command transcription mode=%s elapsed=%.2fs",
            "google" if cloud_transcript else "local-fallback",
            time.perf_counter() - transcription_started,
        )

    return command


def get_last_voice_timings() -> dict[str, float | str]:
    """Return timings for the most recent successful spoken phrase."""
    return dict(_last_voice_timings)


def _voice_text(voice: Any) -> str:
    """Combine the useful Windows voice metadata into searchable text."""
    languages = getattr(voice, "languages", ()) or ()
    decoded_languages = []
    for language in languages:
        if isinstance(language, bytes):
            decoded_languages.append(language.decode("utf-8", errors="ignore"))
        else:
            decoded_languages.append(str(language))
    return " ".join((
        str(getattr(voice, "name", "")),
        str(getattr(voice, "id", "")),
        str(getattr(voice, "gender", "")),
        " ".join(decoded_languages),
    )).casefold()


def _select_preferred_voice(engine) -> str | None:
    """Prefer an installed female English voice, favouring Indian English."""
    voices = engine.getProperty("voices") or []
    override = os.getenv("ALFRED_TTS_VOICE", "").strip().casefold()

    if override:
        for voice in voices:
            if override in _voice_text(voice):
                engine.setProperty("voice", voice.id)
                return voice.id

    female_markers = (
        "female", "zira", "aria", "hazel", "heera", "jenny",
        "susan", "samantha", "sarah", "eva", "sonia",
    )
    female_voices = [
        voice for voice in voices
        if any(marker in _voice_text(voice) for marker in female_markers)
    ]
    if not female_voices:
        return None

    indian_markers = ("en-in", "india", "heera")
    selected = next(
        (
            voice for voice in female_voices
            if any(marker in _voice_text(voice) for marker in indian_markers)
        ),
        female_voices[0],
    )
    engine.setProperty("voice", selected.id)
    return selected.id


class SpeechOutput:
    """Own one speech engine on one dedicated thread.

    Windows SAPI uses COM. Creating the engine and running its event loop on
    the same thread avoids cross-thread COM and pyttsx3 event-loop failures.
    """

    def __init__(self, startup_timeout: float = 15):
        self._jobs: queue.Queue[_SpeechJob | None] = queue.Queue()
        self._ready = threading.Event()
        self._startup_error: Exception | None = None
        self._closed = False
        self._active_job_lock = threading.Lock()
        self._active_job: _SpeechJob | None = None
        self._output_device_name: str | None = None
        self._last_output_check = 0.0
        self._thread = threading.Thread(
            target=self._run,
            name="ALFRED-Local-Speech",
            daemon=True,
        )
        self._thread.start()

        if not self._ready.wait(startup_timeout):
            raise RuntimeError("ALFRED's local speech engine did not initialise in time.")
        if self._startup_error is not None:
            raise RuntimeError(
                f"ALFRED could not initialise local speech output: {self._startup_error}"
            ) from self._startup_error

    def _create_engine(self):
        """Create a local speech engine on this worker's COM thread."""
        driver = "sapi5" if os.name == "nt" else None
        engine = pyttsx3.init(driverName=driver)
        engine.setProperty("rate", 175)
        engine.setProperty("volume", 1.0)
        _select_preferred_voice(engine)
        return engine

    def _run(self) -> None:
        comtypes_module = None
        engine = None
        try:
            if os.name == "nt":
                try:
                    import comtypes
                    comtypes.CoInitialize()
                    comtypes_module = comtypes
                except ImportError:
                    comtypes_module = None

            engine = self._create_engine()
            self._output_device_name = default_speaker_name()
            self._last_output_check = time.monotonic()
            logging.getLogger(__name__).info(
                "Local speech engine ready (default_speaker=%s)",
                self._output_device_name or "Windows default",
            )
        except Exception as error:
            self._startup_error = error
            logging.getLogger(__name__).exception("Local speech engine initialisation failed")
            self._ready.set()
            if comtypes_module is not None:
                try:
                    comtypes_module.CoUninitialize()
                except Exception:
                    pass
            return

        self._ready.set()
        while True:
            job = self._jobs.get()
            if job is None:
                break
            try:
                now = time.monotonic()
                if now - self._last_output_check >= 2.0:
                    self._last_output_check = now
                    current_output = default_speaker_name()
                    if current_output and current_output != self._output_device_name:
                        replacement = self._create_engine()
                        try:
                            engine.stop()
                        except Exception:
                            pass
                        engine = replacement
                        self._output_device_name = current_output
                        logging.getLogger(__name__).info(
                            "Speech output switched to selected audio endpoint: %s",
                            current_output,
                        )

                playback_started = time.perf_counter()
                logging.getLogger(__name__).info(
                    "Local speech playback started (characters=%d, speaker=%s)",
                    len(job.text),
                    self._output_device_name or "Windows default",
                )
                try:
                    interrupted = _speak_using_selected_output(
                        engine, job.text, job.cancelled
                    )
                    if interrupted or job.cancelled.is_set():
                        logging.getLogger(__name__).info(
                            "Local speech playback interrupted by a new user command."
                        )
                except Exception as first_error:
                    # A headset can disappear while a phrase is queued. Rebuild
                    # SAPI once on this same thread to bind to the new endpoint.
                    logging.getLogger(__name__).warning(
                        "Initial speech playback failed; rebuilding local speech engine (%s)",
                        type(first_error).__name__,
                        exc_info=True,
                    )
                    replacement = self._create_engine()
                    try:
                        engine.stop()
                    except Exception:
                        pass
                    engine = replacement
                    self._output_device_name = default_speaker_name()
                    _speak_engine_interruptibly(engine, job.text, job.cancelled)
                if job.cancelled.is_set():
                    logging.getLogger(__name__).info(
                        "Local speech playback interrupted by a new user command."
                    )
                else:
                    logging.getLogger(__name__).info(
                        "Local speech playback completed (elapsed=%.2fs)",
                        time.perf_counter() - playback_started,
                    )
            except Exception as error:
                job.error = error
                logging.getLogger(__name__).exception("Local speech playback failed")
            finally:
                with self._active_job_lock:
                    if self._active_job is job:
                        self._active_job = None
                job.completed.set()

        try:
            engine.stop()
        except Exception:
            pass
        if comtypes_module is not None:
            try:
                comtypes_module.CoUninitialize()
            except Exception:
                logging.getLogger(__name__).debug("COM cleanup failed", exc_info=True)

    def speak(self, message: str, timeout: float = SPEECH_OUTPUT_TIMEOUT) -> None:
        """Queue one utterance and wait for playback to finish."""
        if self._closed or not self._thread.is_alive():
            raise RuntimeError("ALFRED's local speech worker is not running.")

        job = _SpeechJob(message, threading.Event())
        with self._active_job_lock:
            self._active_job = job
            self._jobs.put(job)
        if not job.completed.wait(timeout):
            raise RuntimeError(
                "ALFRED's speech output timed out. Check the Windows output device "
                "and the selected default playback device."
            )
        if job.error is not None:
            raise RuntimeError(
                f"ALFRED could not play the spoken reply: {job.error}"
            ) from job.error

    def interrupt(self) -> bool:
        """Request interruption of the current utterance without crossing COM threads."""
        with self._active_job_lock:
            job = self._active_job
        if job is None or job.completed.is_set():
            return False
        job.cancelled.set()
        return True

    def close(self, timeout: float = 2) -> None:
        """Ask the daemon worker to release its local speech engine."""
        if self._closed:
            return
        self._closed = True
        self._jobs.put(None)
        self._thread.join(timeout=timeout)


def _get_speech_output() -> SpeechOutput:
    """Create the single local speech worker lazily and safely."""
    global _speech_output
    with _speech_output_lock:
        if _speech_output is None or not _speech_output._thread.is_alive():
            _speech_output = SpeechOutput()
        return _speech_output



def interrupt_speech() -> bool:
    """Interrupt current local speech; safe to call from the GUI thread."""
    worker = _speech_output
    return bool(worker is not None and worker.interrupt())


def prepare_speech_text(message: str) -> str:
    """Convert a Markdown reply into clean, speakable prose.

    Code remains in the visible transcript rather than being read line by
    line. Links are announced by their label; formatting markers are omitted.
    """
    text = str(message)
    fence = chr(96) * 3
    tick = chr(96)
    text = re.sub(
        re.escape(fence) + r"[^\n]*\n.*?" + re.escape(fence),
        "Code is displayed in the chat.",
        text,
        flags=re.DOTALL,
    )
    text = re.sub(r"\[([^]]+)\]\((?:[^)]+)\)", r"\1", text)
    text = re.sub(r"(?m)^\s*#{1,6}\s*", "", text)
    text = re.sub(r"(?m)^\s*(?:[-*]|\d+[.)])\s+", "", text)
    text = re.sub(
        re.escape(tick) + r"([^" + re.escape(tick) + r"]+)" + re.escape(tick),
        r"\1",
        text,
    )
    text = re.sub(r"\*\*(.*?)\*\*", r"\1", text)
    text = re.sub(r"(?<!\*)\*([^*\n]+)\*(?!\*)", r"\1", text)
    text = re.sub(r"__([^_]+)__|_([^_]+)_", lambda match: match.group(1) or match.group(2), text)
    text = re.sub(r"https?://\S+", "a web link", text)
    text = re.sub(r"\|", " ", text)
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{2,}", ". ", text)
    text = re.sub(r"\s*\n\s*", ". ", text)
    text = re.sub(r"\s+([,.!?;:])", r"\1", text)
    text = re.sub(r"\.{2,}", ".", text)
    return text.strip()


def speak(message: str) -> None:
    """Speak one reply with the persistent local operating-system voice."""
    if not isinstance(message, str) or not message.strip():
        return
    speakable = prepare_speech_text(message).strip()
    if speakable:
        _get_speech_output().speak(speakable)


def shutdown_speech_output() -> None:
    """Release the TTS worker when ALFRED is explicitly closed."""
    global _speech_output
    with _speech_output_lock:
        worker, _speech_output = _speech_output, None
    if worker is not None:
        worker.close()
