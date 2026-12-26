"""Native runtime idle-generator tests with a mocked Talker (no GGUF model required)."""

import importlib
import json
import sys
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import numpy as np

RUNTIME_DIR = Path(__file__).resolve().parents[2] / "tts-runtime"
if str(RUNTIME_DIR) not in sys.path:
    sys.path.insert(0, str(RUNTIME_DIR))

qwen_ggml_service = importlib.import_module("qwen_ggml_service")


class FakeTalker:
    def __init__(self) -> None:
        self.calls: list[dict[str, object]] = []

    def synthesize(self, **kwargs):
        self.calls.append(kwargs)
        time_axis = np.arange(24000, dtype=np.float32) / 24000
        return 0.16 * np.sin(2 * np.pi * 180 * time_axis), 24000


def make_profile(root: Path, profile_id: str, name: str) -> Path:
    profile = root / profile_id
    profile.mkdir(parents=True)
    (profile / "metadata.json").write_text(
        json.dumps(
            {
                "profile_id": profile_id,
                "name": name,
                "reference_text": "Привет, меня зовут Айри.",
                "num_codebooks": 16,
            }
        ),
        encoding="utf-8",
    )
    (profile / "speaker.spk").write_bytes(b"speaker-embedding")
    (profile / "speaker.rvq").write_bytes(b"rvq-codes")
    return profile


def configure_runtime(monkeypatch, tmp_path: Path):
    profiles = tmp_path / "profiles"
    fillers = tmp_path / "fillers"
    phrases = tmp_path / "filler_phrases.txt"
    make_profile(profiles, "custom-voice", "Пользовательский голос")
    phrases.write_text(
        "# id|kind|mode|text\n"
        "thinking_loop|thinking|loop|Hmm.\n"
        "hesitation_loop|hesitation|loop|Uh.\n",
        encoding="utf-8",
    )
    fake_talker = FakeTalker()
    fake_voice_ref = SimpleNamespace(
        ref_spk_emb=np.zeros((1,), dtype=np.float32),
        ref_codes=np.zeros((1,), dtype=np.int32),
    )

    monkeypatch.setattr(qwen_ggml_service, "PROFILE_DIR", profiles)
    monkeypatch.setattr(qwen_ggml_service, "FILLER_DIR", fillers)
    monkeypatch.setattr(qwen_ggml_service, "FILLER_PHRASES_FILE", phrases)
    monkeypatch.setattr(qwen_ggml_service, "FILLER_RUNTIME_IDLE_SECONDS", 0)
    monkeypatch.setattr(qwen_ggml_service, "_user_requests_pending", 0)
    monkeypatch.setattr(qwen_ggml_service, "_last_user_activity", time.monotonic() - 60)
    monkeypatch.setattr(qwen_ggml_service, "_request_state_lock", threading.Lock())
    monkeypatch.setattr(qwen_ggml_service, "_synthesis_lock", threading.Lock())
    monkeypatch.setattr(qwen_ggml_service, "_load_runtime", lambda _mode: None)
    monkeypatch.setattr(
        qwen_ggml_service,
        "_load_voice_profile",
        lambda _profile_id: (fake_voice_ref, "Привет, меня зовут Айри."),
    )
    monkeypatch.setattr(qwen_ggml_service, "_tts", fake_talker)
    return fillers, fake_talker


def test_idle_generator_creates_one_missing_phrase_per_call(monkeypatch, tmp_path: Path) -> None:
    fillers, talker = configure_runtime(monkeypatch, tmp_path)

    first = qwen_ggml_service._generate_next_filler()
    assert first["status"] == "generated"
    assert first["profile_id"] == "custom-voice"
    assert first["phrase_id"] == "thinking_loop"
    assert (fillers / "custom-voice" / "thinking_loop.wav").is_file()
    assert not (fillers / "custom-voice" / "hesitation_loop.wav").exists()
    assert talker.calls[0]["ref_text"] == "Привет, меня зовут Айри."
    assert talker.calls[0]["lang"] == "English"

    second = qwen_ggml_service._generate_next_filler()
    assert second["status"] == "generated"
    assert second["phrase_id"] == "hesitation_loop"

    complete = qwen_ggml_service._generate_next_filler()
    assert complete["status"] == "complete"
    assert complete["completed"] == 2


def test_idle_generator_skips_when_user_request_is_waiting(monkeypatch, tmp_path: Path) -> None:
    configure_runtime(monkeypatch, tmp_path)
    monkeypatch.setattr(qwen_ggml_service, "_user_requests_pending", 1)
    assert qwen_ggml_service._generate_next_filler() == {"status": "busy"}


def test_profile_replacement_invalidates_old_voice_fillers(monkeypatch, tmp_path: Path) -> None:
    fillers, talker = configure_runtime(monkeypatch, tmp_path)
    qwen_ggml_service._generate_next_filler()
    profile = tmp_path / "profiles" / "custom-voice"
    (profile / "speaker.spk").write_bytes(b"new-speaker-embedding")

    regenerated = qwen_ggml_service._generate_next_filler()
    assert regenerated["status"] == "generated"
    assert regenerated["phrase_id"] == "thinking_loop"
    # The second Talker call is a new generation for the overwritten profile,
    # not a reuse of the previous profile's audio file.
    assert len(talker.calls) == 2
    assert (fillers / "custom-voice" / "thinking_loop.wav").is_file()
    assert not (fillers / "custom-voice" / "hesitation_loop.wav").exists()


def test_catalog_edit_invalidates_only_the_changed_phrase(monkeypatch, tmp_path: Path) -> None:
    fillers, talker = configure_runtime(monkeypatch, tmp_path)
    qwen_ggml_service._generate_next_filler()
    qwen_ggml_service._generate_next_filler()
    profile_dir = fillers / "custom-voice"
    untouched_audio = (profile_dir / "hesitation_loop.wav").read_bytes()
    catalog = tmp_path / "filler_phrases.txt"
    catalog.write_text(
        "# id|kind|mode|text\n"
        "thinking_loop|thinking|loop|Hmm there.\n"
        "hesitation_loop|hesitation|loop|Uh.\n",
        encoding="utf-8",
    )

    regenerated = qwen_ggml_service._generate_next_filler()

    assert regenerated["status"] == "generated"
    assert regenerated["phrase_id"] == "thinking_loop"
    assert len(talker.calls) == 3
    assert (profile_dir / "thinking_loop.wav").is_file()
    assert (profile_dir / "hesitation_loop.wav").read_bytes() == untouched_audio


def test_idle_generator_distributes_work_between_voice_profiles(
    monkeypatch, tmp_path: Path
) -> None:
    fillers, talker = configure_runtime(monkeypatch, tmp_path)
    profiles = tmp_path / "profiles"
    make_profile(profiles, "standard", "Стандартный голос")

    first = qwen_ggml_service._generate_next_filler()
    second = qwen_ggml_service._generate_next_filler()

    assert first["profile_id"] != second["profile_id"]
    assert len(talker.calls) == 2
    assert (fillers / str(first["profile_id"]) / f"{first['phrase_id']}.wav").exists()
    assert (fillers / str(second["profile_id"]) / f"{second['phrase_id']}.wav").exists()


def test_invalid_existing_wav_is_regenerated(monkeypatch, tmp_path: Path) -> None:
    fillers, talker = configure_runtime(monkeypatch, tmp_path)
    profile_dir = fillers / "custom-voice"
    profile_dir.mkdir(parents=True)
    (profile_dir / "thinking_loop.wav").write_bytes(
        b"not a wav file with enough bytes to look plausible"
    )

    result = qwen_ggml_service._generate_next_filler()

    assert result["status"] == "generated"
    assert result["phrase_id"] == "thinking_loop"
    assert len(talker.calls) == 1
    assert qwen_ggml_service._is_valid_filler_wav(profile_dir / "thinking_loop.wav")


def test_loop_preparation_trims_attack_and_builds_a_continuous_seam() -> None:
    sample_rate = 24000
    duration = 1.8
    time_axis = np.arange(int(sample_rate * duration), dtype=np.float32) / sample_rate
    envelope = np.clip(time_axis / 0.25, 0.0, 1.0) * np.clip(
        (duration - time_axis) / 0.25, 0.0, 1.0
    )
    samples = 0.18 * np.sin(2 * np.pi * 180 * time_axis) * envelope

    loop = qwen_ggml_service._make_loopable(samples, sample_rate)

    assert 0.15 <= loop.size / sample_rate <= 0.95
    # The processed first and last samples meet without a large click at loop wrap.
    assert abs(float(loop[0] - loop[-1])) < 0.08
    assert float(np.max(np.abs(loop))) > 0.05
