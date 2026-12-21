"""
@file supertonic_engine.py
@description 음성 합성 서버 — 프라이데이에 내장한 음성(Supertonic 3)으로 문장을 소리로 바꾸는 엔진입니다(`SynthesisEngine`의 구현).
@module engines.tts.supertonic_engine

모델은 설치 파일에 함께 담겨 있어 따로 설치하지 않아도 말합니다. sherpa-onnx(ONNX Runtime)로 CPU에서 돌아
GPU 메모리를 쓰지 않습니다. 목소리는 모델에 든 열 개 가운데 하나를 고릅니다.

모델이 내주는 소리는 문장의 앞뒤에 0.4~0.7초의 무음이 붙어 있습니다. 프라이데이는 문장마다 따로 합성해
이어 말하므로, 그대로 두면 문장 사이가 1초쯤 벌어집니다. 그래서 앞뒤의 무음을 짧게 잘라 냅니다.
"""

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
import numpy.typing as npt

from engines.runtime import EngineLoadError, EngineRunError
from engines.tts.ports import Synthesis
from shared.config.settings import BUILTIN_SPEAKERS, BUILTIN_TTS_MODEL_FILES

# 한국어로 읽습니다. 모델은 글에 섞인 영어 낱말도 읽습니다.
KOREAN = "ko"
# 소리의 크기가 가장 큰 값의 이 비율보다 작으면 무음으로 봅니다.
_SILENCE_RATIO = 0.02
# 잘라 낸 뒤에 앞뒤로 남겨 두는 무음(초). 말의 첫소리와 끝소리가 잘리지 않게 합니다.
_LEAD_SECONDS = 0.05
_TAIL_SECONDS = 0.18
_PCM_PEAK = 32767

Samples = npt.NDArray[np.float32]
# 글과 빠르기의 배수를 받아 -1~1의 소리와 표본 주파수를 내주는 함수.
Generate = Callable[[str, float], tuple[Samples, int]]


@dataclass(frozen=True)
class SupertonicOptions:
    """
    내장 음성을 돌리는 방법.

    @param model_dir: 모델 파일이 놓인 폴더
    @param speaker: 목소리의 이름(F1~F5, M1~M5)
    @param speed: 설정한 보통 빠르기(1이 보통). 요청마다 받는 배수와 곱합니다.
    @param steps: 소리를 다듬는 횟수
    @param cpu_threads: 쓰는 CPU 스레드의 수
    @param language: 읽는 언어의 부호
    """

    model_dir: Path
    speaker: str
    speed: float = 1.0
    steps: int = 8
    cpu_threads: int = 4
    language: str = KOREAN


def speaker_index(speaker: str) -> int:
    """
    목소리의 이름을 모델 안의 번호로 바꿉니다.

    @param speaker: 목소리의 이름(F1~F5, M1~M5)
    @returns: 목소리 파일 안의 순서(0부터)
    @raises EngineLoadError: 모르는 이름일 때
    """
    for index, name in enumerate(BUILTIN_SPEAKERS):
        if name == speaker:
            return index
    raise EngineLoadError(
        f"모르는 목소리입니다: {speaker}. 고를 수 있는 목소리: {', '.join(BUILTIN_SPEAKERS)}"
    )


def trim_silence(samples: Samples, sample_rate: int) -> Samples:
    """
    소리의 앞뒤에 붙은 무음을 잘라 내고 짧은 여백만 남깁니다.

    @param samples: -1~1의 소리
    @param sample_rate: 표본 주파수(Hz)
    @returns: 앞뒤를 잘라 낸 소리. 소리가 전혀 없으면 빈 배열
    """
    if samples.size == 0:
        return samples
    level = np.abs(samples)
    peak = float(level.max())
    if peak <= 0:
        return samples[:0]

    # 1) 소리가 나는 첫 표본과 마지막 표본을 찾습니다.
    loud = np.flatnonzero(level >= peak * _SILENCE_RATIO)
    first = int(loud[0])
    last = int(loud[-1])

    # 2) 여백을 두고 자릅니다.
    start = max(0, first - round(_LEAD_SECONDS * sample_rate))
    end = min(samples.size, last + 1 + round(_TAIL_SECONDS * sample_rate))
    return samples[start:end]


def to_pcm16(samples: Samples) -> bytes:
    """
    -1~1의 소리를 16비트 정수 PCM으로 바꿉니다. 범위를 넘는 값은 끝값으로 누릅니다.

    @param samples: -1~1의 소리
    @returns: 16비트, 한 채널의 PCM
    """
    clipped = np.clip(samples, -1.0, 1.0)
    return (clipped * _PCM_PEAK).astype("<i2").tobytes()


def missing_model_files(model_dir: Path) -> list[str]:
    """
    모델의 폴더에서 빠진 파일을 찾습니다.

    @param model_dir: 모델 파일이 놓인 폴더
    @returns: 없는 파일의 이름
    """
    return [name for name in BUILTIN_TTS_MODEL_FILES if not (model_dir / name).is_file()]


def load_sherpa_voice(options: SupertonicOptions) -> Generate:
    """
    sherpa-onnx로 모델을 올리고, 문장을 소리로 바꾸는 함수를 돌려줍니다.

    @param options: 내장 음성을 돌리는 방법
    @returns: 글과 빠르기를 받아 소리와 표본 주파수를 내주는 함수
    @raises EngineLoadError: 라이브러리가 없거나 모델을 읽지 못했을 때, 고른 목소리가 모델에 없을 때

    모델 파일이 깨져 있으면 sherpa-onnx가 오류를 내지 않고 프로세스를 끝냅니다(까닭은 로그에 남습니다).
    그때는 음성 합성 서버가 0이 아닌 코드로 끝나고, 다시 띄우는 일은 작업 실행기가 합니다.
    """
    # 무거운 라이브러리는 모델을 올릴 때만 읽습니다.
    try:
        import sherpa_onnx
    except ImportError as error:
        raise EngineLoadError(f"sherpa-onnx를 읽지 못했습니다: {error}") from error

    # 1) 모델 파일의 자리를 적습니다.
    folder = options.model_dir
    config: Any = sherpa_onnx.OfflineTtsConfig(
        model=sherpa_onnx.OfflineTtsModelConfig(
            supertonic=sherpa_onnx.OfflineTtsSupertonicModelConfig(
                duration_predictor=str(folder / "duration_predictor.int8.onnx"),
                text_encoder=str(folder / "text_encoder.int8.onnx"),
                vector_estimator=str(folder / "vector_estimator.int8.onnx"),
                vocoder=str(folder / "vocoder.int8.onnx"),
                tts_json=str(folder / "tts.json"),
                unicode_indexer=str(folder / "unicode_indexer.bin"),
                voice_style=str(folder / "voice.bin"),
            ),
            num_threads=options.cpu_threads,
            provider="cpu",
        )
    )
    if not config.validate():
        raise EngineLoadError(f"내장 음성의 모델 설정이 맞지 않습니다: {folder}")

    # 2) 모델을 올리고, 고른 목소리가 들어 있는지 봅니다.
    try:
        voice: Any = sherpa_onnx.OfflineTts(config)
    except (RuntimeError, OSError) as error:
        raise EngineLoadError(f"내장 음성의 모델을 올리지 못했습니다: {error}") from error
    index = speaker_index(options.speaker)
    if index >= int(voice.num_speakers):
        raise EngineLoadError(
            f"모델에 목소리 {options.speaker}가 없습니다(목소리 {voice.num_speakers}개)."
        )

    def generate(text: str, speed: float) -> tuple[Samples, int]:
        generation: Any = sherpa_onnx.GenerationConfig()
        generation.sid = index
        generation.num_steps = options.steps
        generation.speed = speed
        generation.extra["lang"] = options.language
        audio = voice.generate(text, generation)
        return np.asarray(audio.samples, dtype=np.float32), int(audio.sample_rate)

    return generate


class SupertonicEngine:
    """
    내장 음성(Supertonic 3)으로 말하는 엔진.

    @param options: 내장 음성을 돌리는 방법
    @param load_voice: 모델을 올려 합성 함수를 내주는 함수. 비우면 sherpa-onnx를 씁니다. 시험에서는 가짜로 바꿉니다.
    """

    def __init__(
        self,
        options: SupertonicOptions,
        *,
        load_voice: Callable[[SupertonicOptions], Generate] = load_sherpa_voice,
    ) -> None:
        self._options = options
        self._load_voice = load_voice
        self._generate: Generate | None = None

    def load(self) -> None:
        """
        모델을 올립니다.

        @raises EngineLoadError: 모델 파일이 빠졌거나 올리지 못했을 때
        """
        # 목소리의 이름과 모델 파일을 먼저 확인해, 무엇이 틀렸는지 알 수 있게 합니다.
        speaker_index(self._options.speaker)
        missing = missing_model_files(self._options.model_dir)
        if missing:
            raise EngineLoadError(
                f"내장 음성의 모델 파일이 없습니다: {', '.join(missing)} ({self._options.model_dir})"
            )
        self._generate = self._load_voice(self._options)

    def synthesize(self, text: str, speed: float) -> Synthesis:
        """
        문장 하나를 소리로 바꿉니다.

        @param text: 소리 낼 문장
        @param speed: 말하는 빠르기의 배수(1이 설정한 보통 빠르기)
        @returns: 16비트, 한 채널의 소리와 표본 주파수
        @raises EngineRunError: 모델을 올리지 않았거나 소리를 만들지 못했을 때
        """
        if self._generate is None:
            raise EngineRunError("내장 음성의 모델을 아직 올리지 않았습니다")
        try:
            samples, sample_rate = self._generate(text, self._options.speed * speed)
        except (RuntimeError, ValueError) as error:
            raise EngineRunError(f"내장 음성이 문장을 읽지 못했습니다: {error}") from error

        trimmed = trim_silence(samples, sample_rate)
        if trimmed.size == 0:
            raise EngineRunError("내장 음성이 소리를 내주지 않았습니다")
        return Synthesis(audio=to_pcm16(trimmed), sample_rate=sample_rate)

    def close(self) -> None:
        """모델을 내립니다."""
        self._generate = None
