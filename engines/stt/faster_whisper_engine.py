"""
@file faster_whisper_engine.py
@description 음성 인식 서버 — Whisper 모델을 faster-whisper(CTranslate2)로 돌리는 음성 인식 엔진입니다.
@module engines.stt.faster_whisper_engine

faster-whisper는 이 서버에서는 이 파일에서만 부릅니다(규칙 7). 모델은 16kHz의 소리를 받으므로
다른 표본 주파수로 온 소리는 맞춰 바꿉니다. 조용한 구간은 인식에서 빼, 말이 없는 소리를
글로 지어내는 일을 줄입니다. 신뢰도는 모델이 알려 주는 평균 로그 확률에서 셉니다.
"""

import math
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

import numpy as np
from numpy.typing import NDArray

from engines.runtime import EngineLoadError, EngineRunError
from engines.stt.ports import Transcription

MODEL_SAMPLE_RATE = 16000
_INT16_SCALE = 32768.0

type FloatArray = NDArray[np.float32]


class _Segment(Protocol):
    """받아 적은 글의 한 도막."""

    @property
    def text(self) -> str: ...

    @property
    def start(self) -> float: ...

    @property
    def end(self) -> float: ...

    @property
    def avg_logprob(self) -> float: ...


class _WhisperModel(Protocol):
    """이 엔진이 쓰는 faster-whisper 모델의 모양."""

    def transcribe(
        self,
        audio: FloatArray,
        *,
        language: str | None,
        beam_size: int,
        vad_filter: bool,
        condition_on_previous_text: bool,
        hotwords: str | None,
    ) -> tuple[Iterable[_Segment], object]: ...


@dataclass(frozen=True)
class WhisperOptions:
    """
    음성 인식 모델을 올리고 돌리는 방법.

    @param model: 모델의 이름(large-v3-turbo 등)이나 모델이 든 폴더
    @param device: 돌릴 장치(auto, cuda, cpu). 어느 GPU를 쓸지는 여기서 정하지 않습니다.
    @param compute_type: 셈의 정밀도(default, float16, int8 등)
    @param cache_dir: 내려받은 모델을 두는 폴더. 없으면 라이브러리의 기본 자리
    @param language: 받아 적는 말의 언어 부호. 없으면 모델이 알아냅니다.
    @param beam_size: 후보를 몇 개 살피며 받아 적을지
    @param hotwords: 모델에 미리 알려 주는 낱말(부르는 이름 등). 없으면 알려 주지 않습니다.
    """

    model: str
    device: str
    compute_type: str
    cache_dir: Path | None
    language: str | None
    beam_size: int
    hotwords: str | None


def _load_whisper(options: WhisperOptions) -> _WhisperModel:
    """faster-whisper의 모델을 올립니다."""
    from faster_whisper import WhisperModel

    cache_dir = None if options.cache_dir is None else str(options.cache_dir)
    model: _WhisperModel = WhisperModel(
        options.model,
        device=options.device,
        compute_type=options.compute_type,
        download_root=cache_dir,
    )
    return model


def to_model_audio(audio: bytes, sample_rate: int) -> FloatArray:
    """
    PCM 소리를 모델이 받는 모양(16kHz, -1~1의 실수)으로 바꿉니다.

    @param audio: 16비트 정수, 한 채널의 PCM 소리
    @param sample_rate: 표본 주파수(Hz)
    @returns: 16kHz로 맞춘 표본
    """
    samples = np.frombuffer(audio, dtype="<i2").astype(np.float32) / _INT16_SCALE
    if sample_rate == MODEL_SAMPLE_RATE or samples.size == 0:
        return samples

    # 표본 사이를 곧은 선으로 이어 새 자리의 값을 셉니다. 말소리를 알아듣는 데는 이 정도로 충분합니다.
    seconds = samples.size / sample_rate
    target_count = max(1, round(seconds * MODEL_SAMPLE_RATE))
    source_times = np.arange(samples.size, dtype=np.float64) / sample_rate
    target_times = np.arange(target_count, dtype=np.float64) / MODEL_SAMPLE_RATE
    converted: FloatArray = np.interp(target_times, source_times, samples).astype(np.float32)
    return converted


def confidence_of(segments: Iterable[_Segment]) -> float | None:
    """
    도막마다의 평균 로그 확률을 길이로 무게를 두어 모으고, 확률(0~1)로 바꿉니다.

    @param segments: 받아 적은 도막
    @returns: 신뢰도. 도막이 없으면 None
    """
    total_seconds = 0.0
    weighted_logprob = 0.0
    for segment in segments:
        seconds = max(segment.end - segment.start, 0.01)
        total_seconds += seconds
        weighted_logprob += segment.avg_logprob * seconds
    if total_seconds == 0:
        return None
    return min(1.0, math.exp(weighted_logprob / total_seconds))


class FasterWhisperEngine:
    """
    faster-whisper로 도는 음성 인식 엔진(`TranscriptionEngine`의 구현).

    @param options: 모델을 올리고 돌리는 방법
    @param load: 모델을 올리는 함수. 테스트에서 바꿔 넣습니다.
    """

    def __init__(
        self,
        options: WhisperOptions,
        *,
        load: Callable[[WhisperOptions], _WhisperModel] = _load_whisper,
    ) -> None:
        self._options = options
        self._load = load
        self._model: _WhisperModel | None = None

    def load(self) -> None:
        """
        모델을 올립니다.

        @raises EngineLoadError: 올리지 못했을 때(모델이 없고 내려받지도 못함, GPU 라이브러리 없음 등)
        """
        try:
            self._model = self._load(self._options)
        except Exception as error:
            raise EngineLoadError(
                f"음성 인식 모델({self._options.model})을 올리지 못했습니다: {type(error).__name__}"
            ) from error

    def transcribe(self, audio: bytes, sample_rate: int) -> Transcription:
        """
        말 하나의 소리를 글로 바꿉니다.

        @param audio: 16비트 정수, 한 채널의 PCM 소리
        @param sample_rate: 표본 주파수(Hz)
        @returns: 알아들은 글과 신뢰도. 말이 없었으면 빈 글
        @raises EngineRunError: 모델을 올리지 않았거나 처리하지 못했을 때
        """
        if self._model is None:
            raise EngineRunError("음성 인식 모델을 올리지 않았습니다")
        samples = to_model_audio(audio, sample_rate)
        if samples.size == 0:
            return Transcription(text="")

        # 말 하나를 통째로 받아 적습니다. 조용한 구간은 빼고, 앞선 글에 기대지 않습니다.
        try:
            found, _info = self._model.transcribe(
                samples,
                language=self._options.language,
                beam_size=self._options.beam_size,
                vad_filter=True,
                condition_on_previous_text=False,
                hotwords=self._options.hotwords,
            )
            segments = list(found)
        except Exception as error:
            raise EngineRunError(
                f"소리를 글로 바꾸지 못했습니다: {type(error).__name__}"
            ) from error

        text = "".join(segment.text for segment in segments).strip()
        if not text:
            return Transcription(text="")
        return Transcription(text=text, confidence=confidence_of(segments))

    def close(self) -> None:
        """모델을 내립니다."""
        self._model = None
