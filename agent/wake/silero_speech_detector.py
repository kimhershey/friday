"""
@file silero_speech_detector.py
@description 호출과 듣기(HST-WAKE-02) — Silero VAD 모델(ONNX)로 토막이 말소리인지 가리는 감지기입니다.
@module agent.wake.silero_speech_detector

모델은 16kHz의 소리를 512표본(32ms)씩 받아 말소리일 확률을 냅니다. 마이크의 토막 길이가 달라도
되도록 표본을 모아 512개가 찰 때마다 모델에 넣고, 가장 최근의 확률로 가립니다.
모델 파일은 음성 인식 라이브러리(faster-whisper)에 함께 들어 있는 것을 쓰며, 설정으로 바꿀 수 있습니다.
onnxruntime은 이 파일에서만 부릅니다(규칙 7).
"""

from pathlib import Path
from typing import Protocol

import numpy as np
from numpy.typing import NDArray

VAD_SAMPLE_RATE = 16000
# 모델이 한 번에 받는 표본의 수와, 그 앞에 붙여 주는 직전 표본의 수.
WINDOW_SAMPLES = 512
_CONTEXT_SAMPLES = 64
_STATE_SHAPE = (1, 1, 128)
_INT16_SCALE = 32768.0

type FloatArray = NDArray[np.float32]


class SpeechModelError(Exception):
    """말소리 감지 모델을 읽지 못했거나 모양이 기대와 다를 때의 오류."""


class SpeechModel(Protocol):
    """소리 한 창이 말소리일 확률을 내는 모델의 약속."""

    def score(self, window: FloatArray) -> float:
        """
        창 하나의 확률을 냅니다. 앞서 넣은 창들을 기억합니다.

        @param window: -1~1 사이의 표본 `WINDOW_SAMPLES`개
        @returns: 말소리일 확률(0~1)
        """
        ...

    def reset(self) -> None:
        """앞서 넣은 창들을 잊습니다."""
        ...


def bundled_model_path() -> Path:
    """
    음성 인식 라이브러리에 함께 들어 있는 Silero VAD 모델 파일의 자리를 찾습니다.

    @returns: 모델 파일의 경로
    @raises SpeechModelError: 라이브러리에 그 파일이 없을 때
    """
    from faster_whisper.utils import get_assets_path

    path = Path(get_assets_path()) / "silero_vad_v6.onnx"
    if not path.is_file():
        raise SpeechModelError(
            "말소리 감지 모델 파일을 찾지 못했습니다. FRIDAY_AGENT_WAKE_VAD_MODEL_PATH에 "
            "Silero VAD의 ONNX 파일 자리를 적으세요."
        )
    return path


class SileroSpeechModel:
    """
    Silero VAD의 ONNX 모델(`SpeechModel`의 구현).

    @param path: 모델 파일의 경로
    @raises SpeechModelError: 파일을 읽지 못했거나 입력의 모양이 기대와 다를 때
    """

    def __init__(self, path: Path) -> None:
        import onnxruntime

        options = onnxruntime.SessionOptions()
        # 토막마다 불리는 작은 모델이라 스레드 하나로 충분합니다. PC의 다른 일을 방해하지 않습니다.
        options.inter_op_num_threads = 1
        options.intra_op_num_threads = 1
        options.log_severity_level = 3
        try:
            self._session = onnxruntime.InferenceSession(
                str(path), sess_options=options, providers=["CPUExecutionProvider"]
            )
        except Exception as error:
            raise SpeechModelError(f"말소리 감지 모델을 읽지 못했습니다: {path.name}") from error

        # 입력의 이름과 창의 길이가 이 코드가 아는 것과 같은지 봅니다(모델의 판이 바뀌면 달라집니다).
        inputs = {item.name: item.shape for item in self._session.get_inputs()}
        expected_width = WINDOW_SAMPLES + _CONTEXT_SAMPLES
        is_known_shape = (
            set(inputs) == {"input", "h", "c"} and inputs["input"][-1] == expected_width
        )
        if not is_known_shape:
            raise SpeechModelError(f"말소리 감지 모델의 입력이 기대와 다릅니다: {path.name}")
        self._hidden = np.zeros(_STATE_SHAPE, dtype=np.float32)
        self._cell = np.zeros(_STATE_SHAPE, dtype=np.float32)
        self._context = np.zeros(_CONTEXT_SAMPLES, dtype=np.float32)

    def score(self, window: FloatArray) -> float:
        """
        창 하나가 말소리일 확률을 냅니다.

        @param window: -1~1 사이의 표본 `WINDOW_SAMPLES`개
        @returns: 말소리일 확률(0~1)
        """
        frame = np.concatenate([self._context, window]).reshape(1, -1)
        probabilities, self._hidden, self._cell = self._session.run(
            None, {"input": frame, "h": self._hidden, "c": self._cell}
        )
        self._context = window[-_CONTEXT_SAMPLES:]
        return float(np.asarray(probabilities).reshape(-1)[-1])

    def reset(self) -> None:
        """앞서 넣은 창들을 잊습니다."""
        self._hidden = np.zeros(_STATE_SHAPE, dtype=np.float32)
        self._cell = np.zeros(_STATE_SHAPE, dtype=np.float32)
        self._context = np.zeros(_CONTEXT_SAMPLES, dtype=np.float32)


class SileroSpeechDetector:
    """
    모델의 확률로 토막이 말소리인지 가리는 감지기(`SpeechDetector`의 구현).

    @param model: 확률을 내는 모델. 감지기마다 따로 된 것을 줍니다(안에 기억이 있음).
    @param sample_rate: 마이크의 표본 주파수(Hz). 모델이 받는 16kHz여야 합니다.
    @param threshold: 확률이 이 값 이상이면 말소리로 봅니다.
    @raises ValueError: 표본 주파수가 16kHz가 아닐 때
    """

    def __init__(self, model: SpeechModel, *, sample_rate: int, threshold: float) -> None:
        if sample_rate != VAD_SAMPLE_RATE:
            raise ValueError(f"말소리 감지는 {VAD_SAMPLE_RATE}Hz의 소리만 받습니다")
        self._model = model
        self._threshold = threshold
        # 아직 한 창이 차지 않아 남겨 둔 표본.
        self._left = np.zeros(0, dtype=np.float32)
        self._is_speech = False

    def set_threshold(self, threshold: float) -> None:
        """
        말소리로 보는 확률의 문턱을 바꿉니다. 다음 창부터 따릅니다(호출어 감도, UI-06).

        @param threshold: 확률이 이 값 이상이면 말소리로 봅니다.
        """
        self._threshold = threshold

    def is_speech(self, frame: bytes) -> bool:
        """
        토막 하나가 말소리인지 알려 줍니다.

        @param frame: 마이크의 PCM 토막(16비트, 한 채널)
        @returns: 말소리면 True. 토막이 한 창보다 짧아 새로 가리지 못했으면 직전의 판정을 그대로 냅니다.
        """
        samples = np.frombuffer(frame, dtype="<i2").astype(np.float32) / _INT16_SCALE
        pending = np.concatenate([self._left, samples])

        # 한 창이 찰 때마다 모델에 넣고, 가장 최근 창의 판정을 남깁니다.
        window_count = len(pending) // WINDOW_SAMPLES
        for index in range(window_count):
            window = pending[index * WINDOW_SAMPLES : (index + 1) * WINDOW_SAMPLES]
            self._is_speech = self._model.score(window) >= self._threshold
        self._left = pending[window_count * WINDOW_SAMPLES :]
        return self._is_speech

    def reset(self) -> None:
        """지금까지 들은 것을 잊습니다."""
        self._model.reset()
        self._left = np.zeros(0, dtype=np.float32)
        self._is_speech = False
