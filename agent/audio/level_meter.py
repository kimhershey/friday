"""
@file level_meter.py
@description 소리(HST-AUD-06) — 소리 한 토막의 전체 크기와 16개 대역의 크기를 0~255로 잽니다.
@module agent.audio.level_meter

화면의 막대를 움직이는 데만 쓰는 값입니다(UI-09). 대역은 100Hz에서 8kHz까지를 로그 간격으로
나눕니다. 크기는 데시벨로 바꿔, 가장 작은 소리(-60dB)를 0, 가장 큰 소리(0dB)를 255로 옮깁니다.
"""

import itertools
from dataclasses import dataclass

import numpy as np
import numpy.typing as npt

from shared.domain.voice import (
    LEVEL_BAND_COUNT,
    LEVEL_INTERVAL_SECONDS,
    LEVEL_MAX,
    PCM_SAMPLE_BYTES,
)

# 재는 주파수의 범위(Hz).
_LOWEST_HZ = 100.0
_HIGHEST_HZ = 8_000.0
# 이보다 작은 소리는 0으로 봅니다(dB, 가장 큰 소리가 0).
_FLOOR_DB = -60.0
# 16비트 정수의 가장 큰 값. 소리를 -1~1로 옮길 때 나눕니다.
_FULL_SCALE = 32768.0
_SILENT = 1e-9

type _Samples = npt.NDArray[np.float64]


@dataclass(frozen=True)
class Levels:
    """
    소리 한 토막의 크기.

    @param overall: 전체 크기(0~255)
    @param bands: 낮은 대역부터 높은 대역까지의 크기(0~255), 16개
    """

    overall: int
    bands: list[int]


SILENCE = Levels(overall=0, bands=[0] * LEVEL_BAND_COUNT)


def _to_level(amplitude: float) -> int:
    """크기(0~1)를 데시벨로 바꿔 0~255로 옮깁니다."""
    decibels = 20.0 * float(np.log10(max(amplitude, _SILENT)))
    ratio = (decibels - _FLOOR_DB) / -_FLOOR_DB
    return round(min(1.0, max(0.0, ratio)) * LEVEL_MAX)


def peak_level(audio: bytes) -> int:
    """
    소리 한 토막에서 가장 큰 소리의 크기를 잽니다. 마이크로 소리가 들어오는지 볼 때 씁니다.

    @param audio: 16비트 한 채널 PCM
    @returns: 크기(0~255). 토막이 비었으면 0
    """
    usable = len(audio) - len(audio) % PCM_SAMPLE_BYTES
    if usable == 0:
        return 0
    samples = np.frombuffer(audio[:usable], dtype="<i2").astype(np.float64)
    return _to_level(float(np.max(np.abs(samples))) / _FULL_SCALE)


def band_edges(sample_rate: int) -> list[float]:
    """
    대역의 경계 주파수를 냅니다. 표본 주파수가 낮으면 잴 수 있는 데(절반)까지만 나눕니다.

    @param sample_rate: 표본 주파수(Hz)
    @returns: 경계 주파수 17개(낮은 것부터)
    """
    highest = min(_HIGHEST_HZ, sample_rate / 2)
    edges = np.geomspace(_LOWEST_HZ, highest, LEVEL_BAND_COUNT + 1)
    return [float(edge) for edge in edges]


def measure_levels(audio: bytes, sample_rate: int) -> Levels:
    """
    소리 한 토막의 전체 크기와 대역별 크기를 잽니다.

    @param audio: 16비트 정수, 한 채널의 PCM 소리(33ms쯤)
    @param sample_rate: 표본 주파수(Hz)
    @returns: 전체 크기와 16개 대역의 크기. 소리가 없으면 모두 0
    """
    usable_bytes = len(audio) - len(audio) % PCM_SAMPLE_BYTES
    if usable_bytes < PCM_SAMPLE_BYTES * 2:
        return SILENCE
    samples: _Samples = (
        np.frombuffer(audio[:usable_bytes], dtype="<i2").astype(np.float64) / _FULL_SCALE
    )

    # 1) 전체 크기: 제곱 평균의 제곱근.
    overall = _to_level(float(np.sqrt(np.mean(samples**2))))

    # 2) 주파수별 크기: 토막의 양 끝을 눌러(한 창) 주파수로 바꿉니다.
    window = np.hanning(len(samples))
    spectrum = np.abs(np.fft.rfft(samples * window))
    # 사인파 하나의 크기가 그대로 나오게 맞춥니다.
    amplitudes = spectrum * 2.0 / float(np.sum(window))
    frequencies = np.fft.rfftfreq(len(samples), d=1.0 / sample_rate)

    # 3) 대역마다 그 안의 주파수들의 크기를 모읍니다. 좁은 대역은 가장 가까운 주파수 하나를 씁니다.
    edges = band_edges(sample_rate)
    bands: list[int] = []
    for low, high in itertools.pairwise(edges):
        inside = amplitudes[(frequencies >= low) & (frequencies < high)]
        if inside.size == 0:
            center = (low * high) ** 0.5
            inside = amplitudes[[int(np.argmin(np.abs(frequencies - center)))]]
        bands.append(_to_level(float(np.sqrt(np.sum(inside**2)))))
    return Levels(overall=overall, bands=bands)


class LevelStream:
    """이어지는 소리를 정해진 간격으로 끊어 크기를 재는 도구. 토막의 길이가 간격과 달라도 됩니다."""

    def __init__(self, sample_rate: int, interval_seconds: float = LEVEL_INTERVAL_SECONDS) -> None:
        """
        @param sample_rate: 표본 주파수(Hz)
        @param interval_seconds: 측정값 하나를 내는 간격(초)
        """
        self._sample_rate = sample_rate
        self._window_bytes = max(1, round(sample_rate * interval_seconds)) * PCM_SAMPLE_BYTES
        self._pending = bytearray()

    def add(self, audio: bytes) -> Levels | None:
        """
        소리를 더합니다.

        @param audio: 이어지는 PCM 소리
        @returns: 간격만큼 모였으면 그 구간의 크기, 아직이면 None
        """
        self._pending.extend(audio)
        if len(self._pending) < self._window_bytes:
            return None
        # 밀려서 여러 간격이 쌓였으면 가장 최근 간격만 잽니다.
        latest = bytes(self._pending[-self._window_bytes :])
        self._pending.clear()
        return measure_levels(latest, self._sample_rate)

    def clear(self) -> None:
        """모으던 소리를 버립니다."""
        self._pending.clear()
