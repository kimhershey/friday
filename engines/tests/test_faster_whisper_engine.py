"""
@file test_faster_whisper_engine.py
@description 음성 인식 엔진이 소리를 모델에 맞게 바꿔 넘기고, 글과 신뢰도를 모으는지 가짜 모델로 확인합니다.
@module engines.tests.test_faster_whisper_engine
"""

import array
import math
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pytest

from engines.runtime import EngineLoadError, EngineRunError
from engines.stt.__main__ import build_engine
from engines.stt.faster_whisper_engine import (
    FasterWhisperEngine,
    FloatArray,
    WhisperOptions,
    confidence_of,
    to_model_audio,
)
from shared.config.settings import SttEngineSettings

_OPTIONS = WhisperOptions(
    model="large-v3-turbo",
    device="auto",
    compute_type="default",
    cache_dir=None,
    language="ko",
    beam_size=5,
    hotwords="프라이데이",
)


@dataclass(frozen=True)
class _Segment:
    text: str
    start: float
    end: float
    avg_logprob: float


class _Model:
    """받은 것을 적어 두고 정해 둔 도막을 돌려주는 가짜 모델."""

    def __init__(self, *segments: _Segment) -> None:
        self._segments = segments
        self.heard: list[FloatArray] = []
        self.arguments: list[dict[str, object]] = []
        self.error: Exception | None = None

    def transcribe(
        self,
        audio: FloatArray,
        *,
        language: str | None,
        beam_size: int,
        vad_filter: bool,
        condition_on_previous_text: bool,
        hotwords: str | None,
    ) -> tuple[Iterable[_Segment], object]:
        if self.error is not None:
            raise self.error
        self.heard.append(audio)
        self.arguments.append(
            {
                "language": language,
                "beam_size": beam_size,
                "vad_filter": vad_filter,
                "condition_on_previous_text": condition_on_previous_text,
                "hotwords": hotwords,
            }
        )
        return iter(self._segments), None


def _engine(model: _Model) -> FasterWhisperEngine:
    engine = FasterWhisperEngine(_OPTIONS, load=lambda _options: model)
    engine.load()
    return engine


def _pcm(*samples: int) -> bytes:
    return array.array("h", samples).tobytes()


def test_text_is_joined_and_confidence_is_weighted_by_length() -> None:
    model = _Model(
        _Segment(" 프라이데이,", 0.0, 1.0, math.log(0.9)),
        _Segment(" 오늘 날씨 알려 줘 ", 1.0, 4.0, math.log(0.5)),
    )

    result = _engine(model).transcribe(_pcm(0, 16384, -32768), 16000)

    assert result.text == "프라이데이, 오늘 날씨 알려 줘"
    # 긴 도막일수록 무게를 더 둡니다: exp((ln 0.9 * 1 + ln 0.5 * 3) / 4)
    assert result.confidence == pytest.approx(math.exp((math.log(0.9) + 3 * math.log(0.5)) / 4))
    assert model.heard[0].tolist() == [0.0, 0.5, -1.0]
    assert model.arguments == [
        {
            "language": "ko",
            "beam_size": 5,
            "vad_filter": True,
            "condition_on_previous_text": False,
            "hotwords": "프라이데이",
        }
    ]


def test_no_speech_gives_empty_text_without_confidence() -> None:
    # 조용한 구간을 뺀 뒤 남은 말이 없으면 모델은 도막을 내지 않습니다.
    result = _engine(_Model()).transcribe(_pcm(1, 2, 3), 16000)

    assert result.text == ""
    assert result.confidence is None


def test_empty_audio_is_not_sent_to_the_model() -> None:
    model = _Model(_Segment("환청", 0.0, 1.0, -0.1))

    assert _engine(model).transcribe(b"", 16000).text == ""
    assert model.heard == []


def test_other_sample_rates_are_converted_to_the_model_rate() -> None:
    # 48kHz의 1초(올라가는 값)를 넣으면 16kHz의 1초가 됩니다.
    ramp = np.linspace(0, 16000, 48000, endpoint=False).astype("<i2").tobytes()

    converted = to_model_audio(ramp, 48000)

    assert converted.dtype == np.float32
    assert len(converted) == 16000
    assert converted[0] == pytest.approx(0.0)
    assert converted[8000] == pytest.approx(8000 / 32768.0, abs=1e-3)


def test_confidence_never_goes_above_one() -> None:
    assert confidence_of([_Segment("네", 0.0, 0.5, 0.2)]) == 1.0
    assert confidence_of([]) is None


def test_a_model_that_cannot_be_loaded_is_a_load_error() -> None:
    def _load(_options: WhisperOptions) -> _Model:
        raise RuntimeError("CUDA not available")

    engine = FasterWhisperEngine(_OPTIONS, load=_load)

    with pytest.raises(EngineLoadError, match="large-v3-turbo"):
        engine.load()


def test_transcribing_before_loading_or_after_closing_is_a_run_error() -> None:
    model = _Model(_Segment("네", 0.0, 0.5, -0.1))
    engine = FasterWhisperEngine(_OPTIONS, load=lambda _options: model)

    with pytest.raises(EngineRunError):
        engine.transcribe(_pcm(1), 16000)
    engine.load()
    engine.close()
    with pytest.raises(EngineRunError):
        engine.transcribe(_pcm(1), 16000)


def test_a_failing_model_is_a_run_error() -> None:
    model = _Model()
    model.error = RuntimeError("out of memory")

    with pytest.raises(EngineRunError, match="RuntimeError"):
        _engine(model).transcribe(_pcm(1, 2), 16000)


def test_the_engine_is_built_from_settings() -> None:
    settings = SttEngineSettings(language="", hotwords="", _env_file=None)

    engine = build_engine(settings)

    # 비워 둔 언어와 낱말은 모델에 넘기지 않습니다. 모델은 아직 올리지 않았습니다.
    options = engine._options
    assert options.model == "large-v3-turbo"
    assert options.language is None
    assert options.hotwords is None
    assert options.cache_dir == settings.resolved_model_cache_dir
    assert isinstance(options.cache_dir, Path)
