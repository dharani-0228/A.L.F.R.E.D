"""Local-only speaker enrollment and verification for ALFRED.

The model and voice embedding stay on this computer. Raw enrollment recordings
are processed in memory and are never written to disk.
"""
from __future__ import annotations

import json
import logging
import os
import shutil
import threading
import urllib.request
from pathlib import Path
from typing import Any, Iterable



MODEL_FILENAME = "wespeaker_en_voxceleb_resnet34.onnx"
MODEL_URL = (
    "https://github.com/k2-fsa/sherpa-onnx/releases/download/"
    "speaker-recongition-models/wespeaker_en_voxceleb_resnet34.onnx"
)
DEFAULT_THRESHOLD = 0.60

_model_lock = threading.Lock()
_extractor: Any | None = None


def _data_directory() -> Path:
    """Use the shared ALFRED data directory inside the project folder."""
    from core.storage import data_directory

    directory = data_directory()
    directory.mkdir(parents=True, exist_ok=True)

    # Preserve an existing enrollment/model from the previous AppData location.
    legacy_root = Path(os.getenv("LOCALAPPDATA", Path.home() / "AppData" / "Local")) / "ALFRED"
    if legacy_root.resolve() != directory.resolve() and legacy_root.is_dir():
        legacy_profile = legacy_root / "voice_profile.json"
        new_profile = directory / "voice_profile.json"
        if legacy_profile.is_file() and not new_profile.exists():
            shutil.copy2(legacy_profile, new_profile)

        legacy_model = legacy_root / "models" / MODEL_FILENAME
        new_model = directory / "models" / MODEL_FILENAME
        if legacy_model.is_file() and not new_model.exists():
            new_model.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(legacy_model, new_model)

    return directory


def speaker_model_path() -> Path:
    return _data_directory() / "models" / MODEL_FILENAME


def voice_profile_path() -> Path:
    return _data_directory() / "voice_profile.json"


def ensure_speaker_model() -> Path:
    """Download the small ONNX speaker model once, only during enrollment."""
    destination = speaker_model_path()
    if destination.is_file() and destination.stat().st_size > 1_000_000:
        return destination

    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary = destination.with_suffix(destination.suffix + ".download")
    logging.getLogger(__name__).info("Downloading the local speaker-verification model.")
    try:
        request = urllib.request.Request(
            MODEL_URL, headers={"User-Agent": "ALFRED-local-speaker-verification"}
        )
        with urllib.request.urlopen(request, timeout=90) as response, temporary.open("wb") as target:
            while True:
                chunk = response.read(1024 * 1024)
                if not chunk:
                    break
                target.write(chunk)
        if temporary.stat().st_size < 1_000_000:
            raise RuntimeError("The downloaded speaker model is incomplete.")
        temporary.replace(destination)
    except Exception:
        temporary.unlink(missing_ok=True)
        raise
    logging.getLogger(__name__).info("Local speaker-verification model is ready.")
    return destination


def _get_extractor(*, allow_download: bool = False):
    global _extractor
    with _model_lock:
        if _extractor is not None:
            return _extractor

        model_path = speaker_model_path()
        if not model_path.is_file():
            if allow_download:
                model_path = ensure_speaker_model()
            else:
                raise RuntimeError(
                    "The local voice-verification model is not installed. "
                    "Run 'python voice_test.py --enroll-voice' once while connected to the internet."
                )

        try:
            import sherpa_onnx
        except ImportError as error:
            raise RuntimeError(
                "Speaker verification is not installed. Run "
                "'python -m pip install -r requirements-voice.txt'."
            ) from error

        config = sherpa_onnx.SpeakerEmbeddingExtractorConfig(
            model=str(model_path),
            num_threads=2,
            debug=False,
            provider="cpu",
        )
        if not config.validate():
            raise RuntimeError(f"Invalid local speaker model configuration: {config}")
        _extractor = sherpa_onnx.SpeakerEmbeddingExtractor(config)
        return _extractor


def warmup_speaker_verification() -> None:
    """Load the cached local speaker model before hands-free listening starts."""
    _get_extractor(allow_download=False)


def _embedding_from_audio(audio):
    """Create one speaker embedding from a SpeechRecognition AudioData object."""
    import numpy as np

    extractor = _get_extractor()
    # Use the speaker model's 16 kHz input format even when a Bluetooth
    # hands-free microphone captures at 8 kHz.
    raw = audio.get_raw_data(convert_rate=16000, convert_width=2)
    samples = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
    sample_rate = 16000
    duration = len(samples) / max(sample_rate, 1)
    if sample_rate <= 0 or duration < 1.2:
        raise ValueError("The voice sample is too short for reliable speaker verification.")
    if samples.size == 0 or float(np.sqrt(np.mean(samples * samples))) < 0.003:
        raise ValueError("The voice sample is too quiet. Please speak normally and try again.")

    stream = extractor.create_stream()
    stream.accept_waveform(sample_rate=sample_rate, waveform=samples)
    stream.input_finished()
    if not extractor.is_ready(stream):
        raise RuntimeError("The speaker model could not process this voice sample.")
    embedding = np.asarray(extractor.compute(stream), dtype=np.float32).reshape(-1)
    norm = float(np.linalg.norm(embedding))
    if not norm or not np.isfinite(norm):
        raise RuntimeError("The speaker model returned an invalid voice embedding.")
    return embedding / norm


def enroll_voice(audio_samples: Iterable[Any], threshold: float = DEFAULT_THRESHOLD) -> Path:
    """Build a local profile from several live samples without saving recordings."""
    global _extractor
    import numpy as np

    samples = list(audio_samples)
    if len(samples) < 4:
        raise ValueError("Please record at least four voice samples for enrollment.")
    if not 0.35 <= float(threshold) <= 0.90:
        raise ValueError("The speaker threshold must be between 0.35 and 0.90.")

    ensure_speaker_model()
    _get_extractor(allow_download=False)
    embeddings = [_embedding_from_audio(audio) for audio in samples]
    averaged = np.mean(np.stack(embeddings), axis=0)

    # Re-running enrollment appends samples from another connected microphone
    # path (for example laptop mic first, then a Bluetooth TWS).
    destination = voice_profile_path()
    existing_count = 0
    if destination.is_file():
        try:
            existing = json.loads(destination.read_text(encoding="utf-8"))
            if existing.get("model") == MODEL_FILENAME:
                existing_embedding = np.asarray(
                    existing.get("embedding", []), dtype=np.float32
                ).reshape(-1)
                if existing_embedding.size == averaged.size:
                    existing_count = max(1, int(existing.get("sample_count", 1)))
                    averaged = (
                        existing_embedding * existing_count + averaged * len(samples)
                    ) / (existing_count + len(samples))
        except (OSError, ValueError, TypeError, json.JSONDecodeError):
            logging.getLogger(__name__).warning(
                "Could not merge the previous local voice profile; creating a fresh one."
            )

    norm = float(np.linalg.norm(averaged))
    if not norm:
        raise RuntimeError("Could not create a stable voice profile.")
    averaged = averaged / norm
    total_samples = existing_count + len(samples)

    profile = {
        "version": 1,
        "model": MODEL_FILENAME,
        "threshold": float(threshold),
        "sample_count": total_samples,
        "embedding": [float(value) for value in averaged.tolist()],
    }
    temporary = destination.with_suffix(".json.tmp")
    with temporary.open("w", encoding="utf-8") as handle:
        json.dump(profile, handle, separators=(",", ":"))
    temporary.replace(destination)
    try:
        if os.name != "nt":
            destination.chmod(0o600)
    except OSError:
        logging.getLogger(__name__).debug("Could not restrict voice-profile file permissions.")
    logging.getLogger(__name__).info(
        "Local voice profile enrolled from %d live samples; raw recordings were not saved.",
        len(samples),
    )
    return destination


def voice_profile_is_ready() -> bool:
    return voice_profile_path().is_file() and speaker_model_path().is_file()


def verify_speaker(audio) -> tuple[bool, float]:
    """Return whether a sample matches the enrolled speaker and its cosine score."""
    import numpy as np

    profile_path = voice_profile_path()
    if not profile_path.is_file():
        return False, 0.0

    try:
        profile = json.loads(profile_path.read_text(encoding="utf-8"))
        enrolled = np.asarray(profile["embedding"], dtype=np.float32).reshape(-1)
        current = _embedding_from_audio(audio)
        if enrolled.size != current.size:
            raise ValueError("The saved voice profile uses a different embedding model.")
        enrolled_norm = float(np.linalg.norm(enrolled))
        current_norm = float(np.linalg.norm(current))
        if not enrolled_norm or not current_norm:
            return False, 0.0
        score = float(np.dot(enrolled, current) / (enrolled_norm * current_norm))
        configured = os.getenv("ALFRED_SPEAKER_VERIFICATION_THRESHOLD", "").strip()
        threshold = float(configured) if configured else float(
            profile.get("threshold", DEFAULT_THRESHOLD)
        )
        threshold = min(0.90, max(0.35, threshold))
        return score >= threshold, score
    except (OSError, ValueError, KeyError, TypeError, json.JSONDecodeError) as error:
        logging.getLogger(__name__).warning(
            "Local speaker verification could not validate the voice sample: %s", error
        )
        return False, 0.0
