"""Profile creation tests for qwen_ggml_service without loading native GGUF models."""

import importlib
import io
import json
import sys
import wave
from array import array
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

RUNTIME_DIR = Path(__file__).resolve().parents[2] / "tts-runtime"
if str(RUNTIME_DIR) not in sys.path:
    sys.path.insert(0, str(RUNTIME_DIR))
qwen_ggml_service = importlib.import_module("qwen_ggml_service")


def make_reference_wav(*, seconds: float = 3.0, sample_rate: int = 24000) -> bytes:
    frames = int(seconds * sample_rate)
    samples = [int(5000 * np.sin(i / 17.0)) for i in range(frames)]
    output = io.BytesIO()
    with wave.open(output, "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(sample_rate)
        wav.writeframes(array("h", samples).tobytes())
    return output.getvalue()


class FakeBaseTalker:
    def __init__(self) -> None:
        self.received: np.ndarray | None = None

    def extract_voice_ref(self, audio: np.ndarray):
        self.received = audio
        return SimpleNamespace(
            num_codebooks=16,
            ref_spk_emb=np.zeros((1, 4), dtype=np.float32),
            ref_codes=np.zeros((1, 16), dtype=np.int32),
        )


def test_create_profile_extracts_voice_ref_and_writes_atomic_profile(
    monkeypatch, tmp_path: Path
) -> None:
    profiles = tmp_path / "profiles"
    talker = FakeBaseTalker()
    saved: list[tuple[str, str]] = []

    def save_voice_ref(voice_ref, spk_path: str, rvq_path: str) -> None:
        assert voice_ref.num_codebooks == 16
        Path(spk_path).write_bytes(b"speaker-embedding")
        Path(rvq_path).write_bytes(b"rvq-codes")
        saved.append((spk_path, rvq_path))

    monkeypatch.setattr(qwen_ggml_service, "PROFILE_DIR", profiles)
    monkeypatch.setattr(qwen_ggml_service, "_tts", talker)
    monkeypatch.setattr(qwen_ggml_service, "_runtime_mode", "base")
    monkeypatch.setattr(qwen_ggml_service, "_talker_path", Path("base-talker.gguf"))
    monkeypatch.setattr(qwen_ggml_service, "_save_voice_ref", save_voice_ref)
    monkeypatch.setattr(qwen_ggml_service, "_voice_refs", {"custom-test": ("old", "old", "old")})

    reference_wav = make_reference_wav()
    result = qwen_ggml_service._create_voice_profile_from_wav(
        profile_id="custom-test",
        name="Тёплый голос",
        description="Мягкий и спокойный голос.",
        reference_text="Привет! Меня зовут Айри.",
        reference_wav=reference_wav,
    )

    assert result == {"id": "custom-test", "name": "Тёплый голос"}
    profile_dir = profiles / "custom-test"
    assert (profile_dir / "reference.wav").read_bytes() == reference_wav
    reference_txt = (profile_dir / "reference.txt").read_text(encoding="utf-8").strip()
    assert reference_txt == "Привет! Меня зовут Айри."
    assert (profile_dir / "speaker.spk").read_bytes() == b"speaker-embedding"
    assert (profile_dir / "speaker.rvq").read_bytes() == b"rvq-codes"
    metadata = json.loads((profile_dir / "metadata.json").read_text(encoding="utf-8"))
    assert metadata["num_codebooks"] == 16
    assert metadata["name"] == "Тёплый голос"
    assert len(talker.received) == 72000  # 3 seconds at 24 kHz
    assert len(saved) == 1
    assert "custom-test" not in qwen_ggml_service._voice_refs
    assert qwen_ggml_service._valid_voice_profiles()[0][0] == "custom-test"


def test_create_profile_rejects_existing_profile_without_overwriting(
    monkeypatch, tmp_path: Path
) -> None:
    profiles = tmp_path / "profiles"
    existing = profiles / "custom-test"
    existing.mkdir(parents=True)
    (existing / "keep.txt").write_text("preserve", encoding="utf-8")
    monkeypatch.setattr(qwen_ggml_service, "PROFILE_DIR", profiles)
    monkeypatch.setattr(qwen_ggml_service, "_tts", FakeBaseTalker())
    monkeypatch.setattr(qwen_ggml_service, "_runtime_mode", "base")
    monkeypatch.setattr(qwen_ggml_service, "_save_voice_ref", lambda *_args: None)

    with pytest.raises(FileExistsError):
        qwen_ggml_service._create_voice_profile_from_wav(
            profile_id="custom-test",
            name="Тест",
            description="Мягкий голос.",
            reference_text="Привет!",
            reference_wav=make_reference_wav(),
        )
    assert (existing / "keep.txt").read_text(encoding="utf-8") == "preserve"


@pytest.mark.parametrize(
    ("seconds", "sample_rate"),
    [(0.5, 24000), (21.0, 24000), (3.0, 16000)],
)
def test_reference_validation_rejects_wrong_duration_or_sample_rate(seconds, sample_rate) -> None:
    with pytest.raises(ValueError):
        qwen_ggml_service._decode_reference_wav(
            make_reference_wav(seconds=seconds, sample_rate=sample_rate)
        )
