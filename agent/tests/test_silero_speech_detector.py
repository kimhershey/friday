"""
@file test_silero_speech_detector.py
@description 말소리 감지기(HST-WAKE-02)가 토막을 창으로 모아 가리는지, 실제 Silero VAD 모델이 말소리와 다른 소리를 가리는지 확인합니다.
@module agent.tests.test_silero_speech_detector

`data/call-ko-16k.wav`는 음성 합성기(espeak-ng)로 만든 "프라이데이, 불 켜 줘"입니다. 사람의 녹음이 아닙니다.
"""

import math
import wave
from pathlib import Path

import numpy as np
import pytest

from agent.wake.silero_speech_detector import (
    VAD_SAMPLE_RATE,
    WINDOW_SAMPLES,
    FloatArray,
    SileroSpeechDetector,
    SileroSpeechModel,
    SpeechModelError,
    bundled_model_path,
)

_CALL_WAV = Path(__file__).parent / "data" / "call-ko-16k.wav"


class _Model:
    """창의 첫 표본이 크면 말소리라고 하는 가짜 모델."""

    def __init__(self) -> None:
        self.windows: list[FloatArray] = []
        self.reset_count = 0

    def score(self, window: FloatArray) -> float:
        self.windows.append(window)
        return 0.9 if abs(float(window[0])) > 0.1 else 0.1

    def reset(self) -> None:
        self.reset_count += 1


def _pcm(value: int, count: int) -> bytes:
    return np.full(count, value, dtype="<i2").tobytes()


def _detector(model: _Model) -> SileroSpeechDetector:
    return SileroSpeechDetector(model, sample_rate=VAD_SAMPLE_RATE, threshold=0.5)


def test_the_threshold_can_be_changed_while_running() -> None:
    model = _Model()
    detector = _detector(model)
    assert detector.is_speech(_pcm(8000, WINDOW_SAMPLES)) is True

    # 문턱을 가짜 모델이 내는 확률(0.9)보다 높이면 같은 소리를 말소리로 보지 않습니다(호출어 감도).
    detector.set_threshold(0.95)

    assert detector.is_speech(_pcm(8000, WINDOW_SAMPLES)) is False


def test_frames_are_gathered_into_whole_windows() -> None:
    model = _Model()
    detector = _detector(model)

    # 한 창보다 짧은 토막은 모아 두었다가, 창이 차면 가립니다.
    first = detector.is_speech(_pcm(8000, 300))
    second = detector.is_speech(_pcm(8000, 300))

    assert first is False
    assert second is True
    assert [len(window) for window in model.windows] == [WINDOW_SAMPLES]


def test_the_latest_window_decides() -> None:
    model = _Model()
    detector = _detector(model)

    # 한 토막에 창이 둘 들어 있으면 뒤의 창으로 가립니다.
    loud_then_quiet = _pcm(8000, WINDOW_SAMPLES) + _pcm(0, WINDOW_SAMPLES)

    assert detector.is_speech(loud_then_quiet) is False
    assert len(model.windows) == 2


def test_reset_forgets_what_was_heard() -> None:
    model = _Model()
    detector = _detector(model)
    detector.is_speech(_pcm(8000, WINDOW_SAMPLES + 100))

    detector.reset()

    assert model.reset_count == 1
    # 남겨 둔 표본도 버려, 다음 토막은 처음부터 다시 모읍니다.
    assert detector.is_speech(_pcm(8000, 450)) is False
    assert len(model.windows) == 1


def test_other_sample_rates_are_refused() -> None:
    with pytest.raises(ValueError, match="16000"):
        SileroSpeechDetector(_Model(), sample_rate=48000, threshold=0.5)


def _marks(detector: SileroSpeechDetector, samples: FloatArray) -> list[bool]:
    """소리를 한 창씩 넣어 판정을 모읍니다."""
    pcm = (samples * 32767).astype("<i2")
    return [
        detector.is_speech(pcm[start : start + WINDOW_SAMPLES].tobytes())
        for start in range(0, len(pcm) - WINDOW_SAMPLES + 1, WINDOW_SAMPLES)
    ]


def _real_detector() -> SileroSpeechDetector:
    model = SileroSpeechModel(bundled_model_path())
    return SileroSpeechDetector(model, sample_rate=VAD_SAMPLE_RATE, threshold=0.5)


def test_the_real_model_hears_speech_between_silences() -> None:
    with wave.open(str(_CALL_WAV)) as wav:
        assert wav.getframerate() == VAD_SAMPLE_RATE
        speech = np.frombuffer(wav.readframes(wav.getnframes()), dtype="<i2")
    quiet = np.zeros(VAD_SAMPLE_RATE // 2, dtype=np.float32)
    samples = np.concatenate([quiet, speech.astype(np.float32) / 32768.0, quiet])

    marks = _marks(_real_detector(), samples)

    # 앞뒤의 조용한 0.5초(15창)는 말소리가 아니고, 가운데는 대부분 말소리입니다.
    quiet_windows = len(quiet) // WINDOW_SAMPLES
    assert not any(marks[: quiet_windows - 2])
    assert not any(marks[-(quiet_windows - 4) :])
    middle = marks[quiet_windows:-quiet_windows]
    assert sum(middle) > 0.6 * len(middle)


def test_the_real_model_does_not_take_a_tone_or_noise_for_speech() -> None:
    seconds = np.arange(VAD_SAMPLE_RATE, dtype=np.float32) / VAD_SAMPLE_RATE
    tone = (0.25 * np.sin(2 * math.pi * 880.0 * seconds)).astype(np.float32)
    noise = np.random.default_rng(7).normal(0, 0.05, VAD_SAMPLE_RATE).astype(np.float32)

    # 호출 응답음이나 알람음 같은 순음, 선풍기 같은 잡음으로는 듣기 시작하지 않습니다.
    assert not any(_marks(_real_detector(), tone))
    assert not any(_marks(_real_detector(), noise))


def test_a_file_that_is_not_a_model_is_reported_plainly(tmp_path: Path) -> None:
    broken = tmp_path / "broken.onnx"
    broken.write_bytes(b"not a model")

    with pytest.raises(SpeechModelError, match=r"broken\.onnx"):
        SileroSpeechModel(broken)
