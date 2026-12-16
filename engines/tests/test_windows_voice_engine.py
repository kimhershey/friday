"""
@file test_windows_voice_engine.py
@description CosyVoice가 없을 때 Windows 음성(SAPI)으로 말하는 엔진이 규약에 맞는 소리를 내주는지 확인합니다.
@module engines.tests.test_windows_voice_engine
"""

import sys

import pytest

from engines.runtime import EngineLoadError, EngineRunError
from engines.tts.__main__ import build_engine
from engines.tts.cosyvoice_engine import CosyVoiceEngine
from engines.tts.windows_voice_engine import SAMPLE_RATE, WindowsVoiceEngine, sapi_rate
from shared.config.settings import WINDOWS_VOICE_NAME, TtsEngineSettings
from shared.storage.local_file_storage import LocalFileStorage


class _Speaker:
    """받은 글과 빠르기를 적어 두고, 글자마다 두 바이트의 소리를 내주는 가짜 SAPI."""

    def __init__(self, audio: bytes | None = None) -> None:
        self.calls: list[tuple[str, int]] = []
        self._audio = audio

    def __call__(self, text: str, rate: int) -> bytes:
        self.calls.append((text, rate))
        return self._audio if self._audio is not None else b"\x00\x01" * len(text)


def test_speed_multiples_become_sapi_rates() -> None:
    assert sapi_rate(1.0) == 0
    # SAPI의 10은 보통의 약 3배, -10은 약 3분의 1입니다.
    assert sapi_rate(3.0) == 10
    assert sapi_rate(1 / 3) == -10
    assert sapi_rate(1.5) == 4
    assert sapi_rate(0.5) == -6
    assert sapi_rate(100.0) == 10
    assert sapi_rate(0.0) == -10


def test_a_sentence_becomes_16_bit_audio_at_22khz() -> None:
    speaker = _Speaker()
    engine = WindowsVoiceEngine(speed=1.0, speak=speaker, has_voice=lambda: True)
    engine.load()

    result = engine.synthesize("안녕하십니까.", 1.0)

    assert result.sample_rate == SAMPLE_RATE
    assert result.audio == b"\x00\x01" * len("안녕하십니까.")
    assert speaker.calls == [("안녕하십니까.", 0)]


def test_the_set_speed_and_the_requested_speed_are_multiplied() -> None:
    speaker = _Speaker()
    engine = WindowsVoiceEngine(speed=1.5, speak=speaker, has_voice=lambda: True)

    engine.synthesize("빠르게", 2.0)

    assert speaker.calls == [("빠르게", sapi_rate(3.0))]


def test_loading_fails_without_a_korean_voice() -> None:
    engine = WindowsVoiceEngine(speak=_Speaker(), has_voice=lambda: False)

    with pytest.raises(EngineLoadError, match="한국어 음성"):
        engine.load()


def test_no_audio_is_reported_as_a_failure() -> None:
    engine = WindowsVoiceEngine(speak=_Speaker(audio=b""), has_voice=lambda: True)

    with pytest.raises(EngineRunError):
        engine.synthesize("소리 없음", 1.0)


def test_the_server_uses_the_windows_voice_only_when_cosyvoice_is_not_set_up(
    monkeypatch: pytest.MonkeyPatch, tmp_path: object
) -> None:
    storage = LocalFileStorage(tmp_path)  # type: ignore[arg-type]
    monkeypatch.setattr(sys, "platform", "win32")

    fallback = TtsEngineSettings(windows_voice=True, _env_file=None)
    cosyvoice = TtsEngineSettings(
        cosyvoice_python="C:/cosyvoice/python.exe",
        cosyvoice_repo_dir="C:/cosyvoice/repo",
        windows_voice=True,
        _env_file=None,
    )

    assert fallback.uses_windows_voice
    assert fallback.can_speak
    assert fallback.engine_name == WINDOWS_VOICE_NAME
    assert isinstance(build_engine(fallback, storage), WindowsVoiceEngine)
    assert not cosyvoice.uses_windows_voice
    assert isinstance(build_engine(cosyvoice, storage), CosyVoiceEngine)


def test_the_windows_voice_is_not_used_elsewhere_or_when_turned_off(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(sys, "platform", "linux")
    assert not TtsEngineSettings(windows_voice=True, _env_file=None).can_speak

    monkeypatch.setattr(sys, "platform", "win32")
    assert not TtsEngineSettings(windows_voice=False, _env_file=None).can_speak


@pytest.mark.skipif(sys.platform != "win32", reason="Windows의 SAPI가 있어야 합니다")
def test_the_real_windows_voice_speaks_korean() -> None:
    engine = WindowsVoiceEngine()
    try:
        engine.load()
    except EngineLoadError:
        pytest.skip("이 PC에 한국어 Windows 음성이 없습니다")

    result = engine.synthesize("프라이데이입니다.", 1.0)

    assert result.sample_rate == SAMPLE_RATE
    assert len(result.audio) > SAMPLE_RATE  # 0.5초가 넘는 소리
    assert len(result.audio) % 2 == 0
