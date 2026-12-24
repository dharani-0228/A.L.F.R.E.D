import json
from array import array
from types import SimpleNamespace

import numpy as np
import pytest

from interface import voice_assistant, voice_security


def test_speaker_enrollment_merges_samples_from_multiple_audio_setups(
    tmp_path, monkeypatch
):
    profile_path = tmp_path / "voice_profile.json"
    monkeypatch.setattr(
        voice_security, "voice_profile_path", lambda: profile_path
    )
    monkeypatch.setattr(
        voice_security, "ensure_speaker_model", lambda: tmp_path / "speaker.onnx"
    )
    monkeypatch.setattr(
        voice_security, "_get_extractor", lambda **_kwargs: SimpleNamespace()
    )
    monkeypatch.setattr(
        voice_security,
        "_embedding_from_audio",
        lambda sample: np.array([1.0, 0.0] if sample == "laptop" else [0.0, 1.0]),
    )

    voice_security.enroll_voice(["laptop"] * 4)
    voice_security.enroll_voice(["tws"] * 4)

    profile = json.loads(profile_path.read_text(encoding="utf-8"))
    assert profile["sample_count"] == 8
    assert np.allclose(
        profile["embedding"],
        [np.sqrt(0.5), np.sqrt(0.5)],
        atol=1e-6,
    )
    assert "laptop" not in profile_path.read_text(encoding="utf-8")
    assert "tws" not in profile_path.read_text(encoding="utf-8")


def test_speaker_embedding_resamples_bluetooth_audio_to_16khz(monkeypatch):
    stream = SimpleNamespace(
        accept_waveform=lambda **kwargs: setattr(stream, "input", kwargs),
        input_finished=lambda: None,
    )
    extractor = SimpleNamespace(
        create_stream=lambda: stream,
        is_ready=lambda _stream: True,
        compute=lambda _stream: [3.0, 4.0],
    )
    monkeypatch.setattr(
        voice_security, "_get_extractor", lambda **_kwargs: extractor
    )
    samples = array("h", [2000] * (8000 * 2))
    audio = voice_assistant.sr.AudioData(samples.tobytes(), 8000, 2)

    embedding = voice_security._embedding_from_audio(audio)

    assert stream.input["sample_rate"] == 16000
    assert len(stream.input["waveform"]) in {31999, 32000}
    assert np.allclose(embedding, [0.6, 0.8])


def test_speaker_verification_uses_local_profile_threshold(tmp_path, monkeypatch):
    profile_path = tmp_path / "voice_profile.json"
    profile_path.write_text(
        json.dumps({"embedding": [1.0, 0.0], "threshold": 0.6}),
        encoding="utf-8",
    )
    monkeypatch.setattr(
        voice_security, "voice_profile_path", lambda: profile_path
    )
    monkeypatch.setattr(
        voice_security,
        "_embedding_from_audio",
        lambda _audio: np.array([0.8, 0.6], dtype=np.float32),
    )
    monkeypatch.setenv("ALFRED_SPEAKER_VERIFICATION_THRESHOLD", "0.75")

    accepted, score = voice_security.verify_speaker(object())

    assert accepted is True
    assert score == pytest.approx(0.8)


def test_speaker_verification_rejects_a_low_similarity_voice(tmp_path, monkeypatch):

    profile_path = tmp_path / "voice_profile.json"
    profile_path.write_text(
        json.dumps({"embedding": [1.0, 0.0], "threshold": 0.6}),
        encoding="utf-8",
    )
    monkeypatch.setattr(
        voice_security, "voice_profile_path", lambda: profile_path
    )
    monkeypatch.setattr(
        voice_security,
        "_embedding_from_audio",
        lambda _audio: np.array([0.1, 0.9], dtype=np.float32),
    )
    monkeypatch.delenv("ALFRED_SPEAKER_VERIFICATION_THRESHOLD", raising=False)

    accepted, score = voice_security.verify_speaker(object())

    assert accepted is False
    assert score < 0.6
