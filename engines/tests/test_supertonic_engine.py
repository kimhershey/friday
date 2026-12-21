"""
@file test_supertonic_engine.py
@description 프라이데이에 내장한 음성(Supertonic 3)의 엔진이 규약에 맞는 소리를 내주는지, 엔진을 고르는 순서가 맞는지 확인합니다.
@module engines.tests.test_supertonic_engine

진짜 모델로 돌리는 확인은 모델의 폴더를 `FRIDAY_TEST_TTS_MODEL_DIR`에 적었을 때만 합니다.
"""

import os
import sys
from pathlib import Path

import numpy as np
import pytest

from engines.runtime import EngineLoadError, EngineRunError
from engines.tts.__main__ import build_engine, check_engine
from engines.tts.cosyvoice_engine import CosyVoiceEngine
from engines.tts.supertonic_engine import (
    Generate,
    Samples,
    SupertonicEngine,
    SupertonicOptions,
    speaker_index,
    to_pcm16,
    trim_silence,
)
from engines.tts.windows_voice_engine import WindowsVoiceEngine
from shared.config.settings import (
    BUILTIN_SPEAKERS,
    BUILTIN_TTS_MODEL_FILES,
    BUILTIN_VOICE_NAME,
    TtsEngineSettings,
)
from shared.storage.local_file_storage import LocalFileStorage

_RATE = 44_100
_REAL_MODEL_VARIABLE = "FRIDAY_TEST_TTS_MODEL_DIR"


def _model_folder(folder: Path) -> Path:
    """모델 파일의 이름만 갖춘 빈 폴더를 만듭니다."""
    folder.mkdir(parents=True, exist_ok=True)
    for name in BUILTIN_TTS_MODEL_FILES:
        (folder / name).write_bytes(b"x")
    return folder


def _padded_tone(lead_seconds: float, tone_seconds: float, tail_seconds: float) -> Samples:
    """앞뒤에 무음이 붙은 소리를 만듭니다."""
    tone = np.full(round(tone_seconds * _RATE), 0.5, dtype=np.float32)
    lead = np.zeros(round(lead_seconds * _RATE), dtype=np.float32)
    tail = np.zeros(round(tail_seconds * _RATE), dtype=np.float32)
    return np.concatenate([lead, tone, tail])


class _Voice:
    """받은 글과 빠르기를 적어 두고 정해 둔 소리를 내주는 가짜 모델."""

    def __init__(self, samples: Samples | None = None) -> None:
        self.calls: list[tuple[str, float]] = []
        self.loaded: list[SupertonicOptions] = []
        self._samples = _padded_tone(0.4, 1.0, 0.6) if samples is None else samples

    def load(self, options: SupertonicOptions) -> Generate:
        self.loaded.append(options)
        return self._generate

    def _generate(self, text: str, speed: float) -> tuple[Samples, int]:
        self.calls.append((text, speed))
        return self._samples, _RATE


def _engine(
    folder: Path, voice: _Voice, *, speaker: str = "F1", speed: float = 1.0
) -> SupertonicEngine:
    options = SupertonicOptions(model_dir=folder, speaker=speaker, speed=speed)
    return SupertonicEngine(options, load_voice=voice.load)


def test_speaker_names_follow_the_order_in_the_voice_file() -> None:
    assert speaker_index("F1") == 0
    assert speaker_index("F5") == 4
    assert speaker_index("M1") == 5
    assert speaker_index("M5") == len(BUILTIN_SPEAKERS) - 1
    with pytest.raises(EngineLoadError):
        speaker_index("X9")


def test_silence_around_the_speech_is_cut_to_a_short_margin() -> None:
    trimmed = trim_silence(_padded_tone(0.4, 1.0, 0.6), _RATE)

    # 소리는 1초이고, 앞에 0.05초, 뒤에 0.18초만 남깁니다.
    assert trimmed.size == pytest.approx((1.0 + 0.05 + 0.18) * _RATE, abs=2)
    assert trimmed[0] == 0
    assert trimmed[round(0.05 * _RATE) + 1] == pytest.approx(0.5)


def test_speech_with_little_silence_is_left_whole_and_no_sound_becomes_empty() -> None:
    tight = _padded_tone(0.01, 0.5, 0.02)

    assert trim_silence(tight, _RATE).size == tight.size
    assert trim_silence(np.zeros(1000, dtype=np.float32), _RATE).size == 0
    assert trim_silence(np.zeros(0, dtype=np.float32), _RATE).size == 0


def test_samples_become_16_bit_pcm_and_loud_ones_are_clipped() -> None:
    audio = to_pcm16(np.array([0.0, 1.0, -1.0, 2.0, -3.0], dtype=np.float32))

    assert np.frombuffer(audio, dtype="<i2").tolist() == [0, 32767, -32767, 32767, -32767]


def test_a_sentence_becomes_trimmed_16_bit_audio(tmp_path: Path) -> None:
    voice = _Voice()
    engine = _engine(_model_folder(tmp_path), voice)
    engine.load()

    result = engine.synthesize("안녕하십니까.", 1.0)

    assert result.sample_rate == _RATE
    assert len(result.audio) % 2 == 0
    assert len(result.audio) // 2 == pytest.approx((1.0 + 0.05 + 0.18) * _RATE, abs=2)
    assert voice.calls == [("안녕하십니까.", 1.0)]
    assert voice.loaded[0].speaker == "F1"


def test_the_set_speed_and_the_requested_speed_are_multiplied(tmp_path: Path) -> None:
    voice = _Voice()
    engine = _engine(_model_folder(tmp_path), voice, speed=1.2)
    engine.load()

    engine.synthesize("빠르게", 1.5)

    assert voice.calls[0][1] == pytest.approx(1.8)


def test_missing_model_files_are_named_when_loading(tmp_path: Path) -> None:
    folder = _model_folder(tmp_path)
    (folder / "voice.bin").unlink()

    with pytest.raises(EngineLoadError, match=r"voice\.bin"):
        _engine(folder, _Voice()).load()


def test_an_unknown_speaker_is_refused_when_loading(tmp_path: Path) -> None:
    with pytest.raises(EngineLoadError, match="모르는 목소리"):
        _engine(_model_folder(tmp_path), _Voice(), speaker="F9").load()


def test_speaking_before_loading_or_getting_no_sound_is_a_failure(tmp_path: Path) -> None:
    folder = _model_folder(tmp_path)
    not_loaded = _engine(folder, _Voice())
    silent = _engine(folder, _Voice(samples=np.zeros(0, dtype=np.float32)))
    silent.load()

    with pytest.raises(EngineRunError):
        not_loaded.synthesize("아직", 1.0)
    with pytest.raises(EngineRunError):
        silent.synthesize("소리 없음", 1.0)


def test_closing_takes_the_model_down(tmp_path: Path) -> None:
    engine = _engine(_model_folder(tmp_path), _Voice())
    engine.load()
    engine.close()

    with pytest.raises(EngineRunError):
        engine.synthesize("내린 뒤", 1.0)


def test_the_server_speaks_with_the_builtin_voice_when_its_model_is_there(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    storage = LocalFileStorage(tmp_path / "storage")
    model = _model_folder(tmp_path / "supertonic-3")
    # Windows에서도 모델이 있으면 Windows 음성보다 내장 음성이 먼저입니다.
    monkeypatch.setattr(sys, "platform", "win32")

    builtin = TtsEngineSettings(builtin_voice=True, builtin_model_dir=model, _env_file=None)
    cosyvoice = TtsEngineSettings(
        cosyvoice_python="C:/cosyvoice/python.exe",
        cosyvoice_repo_dir="C:/cosyvoice/repo",
        builtin_voice=True,
        builtin_model_dir=model,
        _env_file=None,
    )
    turned_off = TtsEngineSettings(
        builtin_model_dir=model, builtin_voice=False, windows_voice=True, _env_file=None
    )

    assert builtin.uses_builtin_voice
    assert not builtin.uses_windows_voice
    assert builtin.can_speak
    assert builtin.engine_name == BUILTIN_VOICE_NAME
    assert isinstance(build_engine(builtin, storage), SupertonicEngine)
    # CosyVoice를 설정했으면 그것이 먼저입니다.
    assert not cosyvoice.uses_builtin_voice
    assert isinstance(build_engine(cosyvoice, storage), CosyVoiceEngine)
    # 내장 음성을 꺼 두면 Windows 음성으로 넘어갑니다.
    assert not turned_off.uses_builtin_voice
    assert isinstance(build_engine(turned_off, storage), WindowsVoiceEngine)


def test_the_builtin_voice_also_speaks_outside_windows(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(sys, "platform", "linux")
    model = _model_folder(tmp_path / "supertonic-3")

    with_model = TtsEngineSettings(builtin_voice=True, builtin_model_dir=model, _env_file=None)
    without_model = TtsEngineSettings(
        builtin_voice=True, builtin_model_dir=tmp_path / "none", _env_file=None
    )

    assert with_model.can_speak
    # 모델이 없으면 말할 방법이 없습니다.
    assert not without_model.can_speak


def test_the_model_installed_with_friday_is_found_before_a_downloaded_one(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    runtime = tmp_path / "runtime"
    bundled = _model_folder(runtime / "tts-model" / "supertonic-3")
    downloaded = _model_folder(tmp_path / "downloaded")
    settings = TtsEngineSettings(builtin_voice=True, builtin_model_dir=downloaded, _env_file=None)

    monkeypatch.delenv("FRIDAY_RUNTIME_DIR", raising=False)
    assert settings.builtin_model_path == downloaded
    monkeypatch.setenv("FRIDAY_RUNTIME_DIR", str(runtime))
    assert settings.builtin_model_path == bundled
    # 함께 담긴 폴더에서 파일이 빠졌으면 받아 둔 것을 씁니다.
    (bundled / "vocoder.int8.onnx").unlink()
    assert settings.builtin_model_path == downloaded


def test_the_check_reports_that_there_is_no_engine(tmp_path: Path) -> None:
    said: list[str] = []
    settings = TtsEngineSettings(
        builtin_voice=True, builtin_model_dir=tmp_path / "none", _env_file=None
    )

    code = check_engine(settings, LocalFileStorage(tmp_path / "storage"), said.append)

    assert code == 1
    assert "엔진이 없습니다" in said[0]


@pytest.mark.skipif(
    not os.environ.get(_REAL_MODEL_VARIABLE), reason="진짜 모델의 폴더를 적었을 때만 돌립니다"
)
def test_the_check_speaks_with_the_real_model(tmp_path: Path) -> None:
    said: list[str] = []
    settings = TtsEngineSettings(
        builtin_voice=True,
        builtin_model_dir=Path(os.environ[_REAL_MODEL_VARIABLE]),
        _env_file=None,
    )

    code = check_engine(settings, LocalFileStorage(tmp_path / "storage"), said.append)

    assert code == 0
    assert "소리" in said[-1]


@pytest.mark.skipif(
    not os.environ.get(_REAL_MODEL_VARIABLE), reason="진짜 모델의 폴더를 적었을 때만 돌립니다"
)
def test_the_real_model_speaks_korean() -> None:
    folder = Path(os.environ[_REAL_MODEL_VARIABLE])
    engine = SupertonicEngine(SupertonicOptions(model_dir=folder, speaker="F1"))
    engine.load()

    result = engine.synthesize("네. 알겠습니다.", 1.0)
    engine.close()

    seconds = len(result.audio) / 2 / result.sample_rate
    assert result.sample_rate == _RATE
    # 짧은 문장은 앞뒤의 무음을 자르면 2초가 안 됩니다.
    assert 0.5 < seconds < 2.0
    assert np.abs(np.frombuffer(result.audio, dtype="<i2")).max() > 1000
