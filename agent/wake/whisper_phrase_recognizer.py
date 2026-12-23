"""
@file whisper_phrase_recognizer.py
@description 호출과 듣기(HST-WAKE-01) — 말의 첫머리를 작은 Whisper 모델(faster-whisper)로 받아 적는 인식기입니다.
@module agent.wake.whisper_phrase_recognizer

호출어를 가리는 데만 쓰는 작은 모델이며, 이 프로세스 안에서 CPU로 돕니다. 명령을 받아 적는
음성 인식 서버(IF-07)와는 따로입니다. faster-whisper는 이 파일에서만 부릅니다(규칙 7).
모델은 처음 쓸 때 한 번 읽습니다. PC에 없으면 그때 내려받으므로 인터넷이 필요합니다.
"""

import threading
import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

import numpy as np
from numpy.typing import NDArray

from agent.wake.wake_judge import HeardPhrase

RECOGNIZER_SAMPLE_RATE = 16000
_INT16_SCALE = 32768.0
# 받아 적은 도막이 없을 때 알리는, 말이 없을 확률.
_NO_SPEECH = 1.0


class PhraseModelError(Exception):
    """호출어를 가리는 인식 모델을 읽지 못했을 때의 오류."""


class _Segment(Protocol):
    """받아 적은 글의 한 도막."""

    @property
    def text(self) -> str: ...

    @property
    def no_speech_prob(self) -> float: ...


class _WhisperModel(Protocol):
    """이 인식기가 쓰는 faster-whisper 모델의 모양."""

    def transcribe(
        self,
        audio: NDArray[np.float32],
        *,
        language: str,
        beam_size: int,
        without_timestamps: bool,
        condition_on_previous_text: bool,
        hotwords: str | None,
    ) -> tuple[Iterable[_Segment], object]: ...


@dataclass(frozen=True)
class PhraseModelOptions:
    """
    인식 모델을 읽는 방법.

    @param model: 모델의 이름(tiny, base, small 등)이나 모델이 든 폴더
    @param device: 돌릴 장치(cpu, cuda, auto). 고르는 일은 설정이 맡습니다.
    @param compute_type: 셈의 정밀도(int8, float16 등)
    @param cpu_threads: 쓰는 CPU 스레드의 수. 0이면 라이브러리가 정합니다.
    @param cache_dir: 내려받은 모델을 두는 폴더. 없으면 라이브러리의 기본 자리
    @param language: 받아 적는 말의 언어 부호
    @param hint: 인식기에 미리 알려 주는 낱말(호출어). 없으면 알려 주지 않습니다.
    """

    model: str
    device: str
    compute_type: str
    cpu_threads: int
    cache_dir: Path | None
    language: str
    hint: str | None


def _load_whisper(options: PhraseModelOptions) -> _WhisperModel:
    """faster-whisper의 모델을 읽습니다."""
    from faster_whisper import WhisperModel

    cache_dir = None if options.cache_dir is None else str(options.cache_dir)
    model: _WhisperModel = WhisperModel(
        options.model,
        device=options.device,
        compute_type=options.compute_type,
        cpu_threads=options.cpu_threads,
        download_root=cache_dir,
    )
    return model


class WhisperPhraseRecognizer:
    """
    작은 Whisper 모델로 짧은 소리를 받아 적는 인식기(`PhraseRecognizer`의 구현).

    @param options: 모델을 읽는 방법
    @param load: 모델을 읽는 함수. 테스트에서 바꿔 넣습니다.
    @param retry_seconds: 모델을 읽지 못한 뒤 이만큼 지나야 다시 읽어 봅니다. 말소리마다 내려받기를
        되풀이하지 않게 합니다.
    @param clock: 지금 시각(초)을 주는 함수. 테스트에서 바꿔 넣습니다.
    """

    def __init__(
        self,
        options: PhraseModelOptions,
        *,
        load: Callable[[PhraseModelOptions], _WhisperModel] = _load_whisper,
        retry_seconds: float = 60.0,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._options = options
        self._load = load
        self._retry_seconds = retry_seconds
        self._clock = clock
        self._model: _WhisperModel | None = None
        self._failed_at: float | None = None
        self._lock = threading.Lock()

    def load(self) -> None:
        """
        모델을 미리 읽어 둡니다. 시간이 걸리므로 다른 스레드에서 부릅니다.

        @raises PhraseModelError: 모델을 읽지 못했을 때(PC에 없고 내려받지도 못함 등)
        """
        self._ready()

    def transcribe(self, audio: bytes, sample_rate: int, *, with_hint: bool = True) -> HeardPhrase:
        """
        소리를 받아 적습니다.

        @param audio: PCM 소리(16비트, 한 채널)
        @param sample_rate: 표본 주파수(Hz). 16kHz여야 합니다.
        @param with_hint: 모델에 호출어를 미리 알려 줄지. 끄면 들린 대로만 받아 적습니다.
        @returns: 받아 적은 글과 말이 없을 확률. 알아듣지 못했으면 빈 글
        @raises ValueError: 표본 주파수가 16kHz가 아닐 때
        @raises PhraseModelError: 모델을 읽지 못했을 때
        """
        if sample_rate != RECOGNIZER_SAMPLE_RATE:
            raise ValueError(f"호출어 인식은 {RECOGNIZER_SAMPLE_RATE}Hz의 소리만 받습니다")
        samples = np.frombuffer(audio, dtype="<i2").astype(np.float32) / _INT16_SCALE
        if samples.size == 0:
            return HeardPhrase(text="", no_speech_probability=_NO_SPEECH)

        # 짧은 소리 하나를 빠르게 받아 적습니다. 앞선 글에 기대지 않고, 시각도 세지 않습니다.
        segments, _info = self._ready().transcribe(
            samples,
            language=self._options.language,
            beam_size=1,
            without_timestamps=True,
            condition_on_previous_text=False,
            hotwords=self._options.hint if with_hint else None,
        )
        heard = list(segments)
        if not heard:
            return HeardPhrase(text="", no_speech_probability=_NO_SPEECH)
        # 첫머리는 한 도막에 다 들어갑니다. 말이 없을 확률은 소리의 맨 앞을 보고 셈한 첫 도막의 값을 씁니다.
        return HeardPhrase(
            text="".join(segment.text for segment in heard).strip(),
            no_speech_probability=float(heard[0].no_speech_prob),
        )

    def _ready(self) -> _WhisperModel:
        """읽어 둔 모델을 돌려줍니다. 아직이면 지금 읽습니다."""
        with self._lock:
            if self._model is not None:
                return self._model
            message = (
                f"호출어를 가리는 인식 모델({self._options.model})을 읽지 못했습니다. "
                "처음 쓸 때는 모델을 내려받으므로 인터넷이 필요합니다."
            )
            # 방금 읽지 못했으면 잠깐은 다시 해 보지 않습니다.
            now = self._clock()
            is_too_soon = (
                self._failed_at is not None and now - self._failed_at < self._retry_seconds
            )
            if is_too_soon:
                raise PhraseModelError(message)
            try:
                self._model = self._load(self._options)
            except Exception as error:
                self._failed_at = now
                raise PhraseModelError(message) from error
            return self._model
