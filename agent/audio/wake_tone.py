"""
@file wake_tone.py
@description 소리(HST-AUD) — 호출 응답음(VR-03)의 소리 토막을 만드는 계산입니다.
@module agent.audio.wake_tone

호출어만 불렀을 때 "듣고 있다"는 뜻으로 내는 짧은 소리입니다. 파일로 두지 않고 그때 만듭니다.
낮은 음에서 높은 음으로 두 번 짧게 울립니다. 말소리로 잘못 듣지 않게 순음으로 만듭니다.
"""

import array
import math
from collections.abc import Sequence
from dataclasses import dataclass

WAKE_TONE_SAMPLE_RATE = 16000
# 차례로 내는 음의 높이(Hz)와 길이(초).
_NOTES = ((660.0, 0.07), (990.0, 0.09))
# 음의 처음과 끝을 부드럽게 하는 길이(초).
_FADE_SECONDS = 0.01
_INT16_MAX = 32767


@dataclass(frozen=True)
class Tone:
    """
    스피커로 낼 짧은 소리.

    @param audio: 16비트 한 채널 PCM
    @param sample_rate: 표본 주파수(Hz)
    """

    audio: bytes
    sample_rate: int


def _note(frequency: float, seconds: float, volume: float) -> list[int]:
    """음 하나를 만듭니다."""
    count = int(WAKE_TONE_SAMPLE_RATE * seconds)
    fade = max(1, int(WAKE_TONE_SAMPLE_RATE * _FADE_SECONDS))
    samples: list[int] = []
    for index in range(count):
        envelope = min(1.0, index / fade, (count - 1 - index) / fade)
        value = math.sin(2 * math.pi * frequency * index / WAKE_TONE_SAMPLE_RATE)
        samples.append(int(value * envelope * volume * _INT16_MAX))
    return samples


def build_tone(notes: Sequence[tuple[float, float]], volume: float) -> Tone:
    """
    음을 차례로 이어 짧은 소리를 만듭니다.

    @param notes: 차례로 낼 음의 높이(Hz)와 길이(초)
    @param volume: 소리 크기(0~1)
    @returns: 스피커로 낼 소리
    """
    samples: list[int] = []
    for frequency, seconds in notes:
        samples.extend(_note(frequency, seconds, min(volume, 1.0)))
    return Tone(audio=array.array("h", samples).tobytes(), sample_rate=WAKE_TONE_SAMPLE_RATE)


def build_wake_tone(volume: float) -> Tone | None:
    """
    호출 응답음을 만듭니다.

    @param volume: 소리 크기(0~1). 0이면 응답음을 내지 않습니다.
    @returns: 응답음. 내지 않기로 했으면 None
    """
    if volume <= 0:
        return None
    return build_tone(_NOTES, volume)
