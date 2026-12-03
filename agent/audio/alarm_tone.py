"""
@file alarm_tone.py
@description 소리(HST-AUD) — 알람음의 소리 토막을 만들고 크기를 조절하는 계산입니다(SC-02).
@module agent.audio.alarm_tone

알람음은 파일로 두지 않고 그때그때 만듭니다. 두 번 울리고 쉬는 짧은 소리를 되풀이하며,
울리기 시작한 뒤로 시간이 갈수록 소리를 키웁니다. 장치를 모르는 계산만 여기에 둡니다.
"""

import array
import math

# 알람음의 표본 주파수(Hz)와 음의 높이(Hz).
ALARM_SAMPLE_RATE = 16000
_TONE_HZ = 880.0
# 한 바퀴: 울림, 짧은 쉼, 울림, 긴 쉼(초).
_PATTERN_SECONDS = ((0.18, True), (0.10, False), (0.18, True), (0.54, False))
# 울림의 처음과 끝을 부드럽게 하는 길이(초). 딱 끊기는 소리가 나지 않게 합니다.
_FADE_SECONDS = 0.01
# 가장 클 때의 진폭(16비트 정수의 가장 큰 값에 대한 비율).
_PEAK = 0.8
_INT16_MAX = 32767


def _tone(seconds: float) -> list[int]:
    """한 번의 울림을 만듭니다."""
    count = int(ALARM_SAMPLE_RATE * seconds)
    fade = max(1, int(ALARM_SAMPLE_RATE * _FADE_SECONDS))
    samples: list[int] = []
    for index in range(count):
        envelope = min(1.0, index / fade, (count - 1 - index) / fade)
        value = math.sin(2 * math.pi * _TONE_HZ * index / ALARM_SAMPLE_RATE)
        samples.append(int(value * envelope * _PEAK * _INT16_MAX))
    return samples


def build_alarm_cycle() -> bytes:
    """
    알람음 한 바퀴(두 번 울리고 쉼)를 가장 큰 소리로 만듭니다.

    @returns: 16비트 한 채널 PCM. 표본 주파수는 `ALARM_SAMPLE_RATE`입니다.
    """
    samples: list[int] = []
    for seconds, is_tone in _PATTERN_SECONDS:
        if is_tone:
            samples.extend(_tone(seconds))
        else:
            samples.extend([0] * int(ALARM_SAMPLE_RATE * seconds))
    return array.array("h", samples).tobytes()


def alarm_volume(elapsed_seconds: float, *, start_volume: float, ramp_seconds: float) -> float:
    """
    울리기 시작한 뒤로 지난 시간에 맞는 소리 크기를 셉니다. 처음 크기에서 가장 큰 크기(1)까지 고르게 키웁니다.

    @param elapsed_seconds: 울리기 시작한 뒤로 지난 시간
    @param start_volume: 처음의 소리 크기(0~1)
    @param ramp_seconds: 가장 커질 때까지 걸리는 시간. 0이면 처음부터 가장 큽니다.
    @returns: 소리 크기(0~1)
    """
    if ramp_seconds <= 0 or elapsed_seconds >= ramp_seconds:
        return 1.0
    progress = max(0.0, elapsed_seconds) / ramp_seconds
    return start_volume + (1.0 - start_volume) * progress


def scale_pcm(audio: bytes, volume: float) -> bytes:
    """
    소리 토막의 크기를 줄입니다.

    @param audio: 16비트 한 채널 PCM
    @param volume: 소리 크기(0~1)
    @returns: 크기를 줄인 PCM
    """
    samples = array.array("h")
    samples.frombytes(audio)
    scaled = array.array("h", (int(sample * volume) for sample in samples))
    return scaled.tobytes()
