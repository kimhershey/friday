"""
@file test_level_meter.py
@description 소리 크기 측정값(HST-AUD-06)이 조용함, 크기, 주파수 대역을 제대로 가리는지 확인합니다.
@module agent.tests.test_level_meter
"""

import numpy as np
import pytest

from agent.audio.level_meter import SILENCE, LevelStream, band_edges, measure_levels
from shared.domain.voice import LEVEL_BAND_COUNT, LEVEL_MAX

_SAMPLE_RATE = 16_000
# 33ms 분량.
_SAMPLES = 528


def _sine(frequency: float, amplitude: float, *, sample_rate: int = _SAMPLE_RATE) -> bytes:
    """사인파 한 토막을 16비트 PCM으로 만듭니다."""
    samples = round(_SAMPLES * sample_rate / _SAMPLE_RATE)
    times = np.arange(samples) / sample_rate
    wave = amplitude * np.sin(2 * np.pi * frequency * times)
    return (wave * 32767).astype("<i2").tobytes()


def test_silence_measures_zero() -> None:
    levels = measure_levels(bytes(_SAMPLES * 2), _SAMPLE_RATE)

    assert levels == SILENCE
    assert len(levels.bands) == LEVEL_BAND_COUNT


def test_too_short_audio_measures_zero() -> None:
    assert measure_levels(b"", _SAMPLE_RATE) == SILENCE
    assert measure_levels(b"\x01\x02\x03", _SAMPLE_RATE) == SILENCE


def test_tone_rises_only_in_its_band() -> None:
    levels = measure_levels(_sine(1000.0, 0.5), _SAMPLE_RATE)

    # 1kHz는 아홉째 대역(894~1176Hz)에 듭니다.
    loudest = max(range(LEVEL_BAND_COUNT), key=lambda index: levels.bands[index])
    assert loudest == 8
    assert levels.bands[8] > 200
    others = [level for index, level in enumerate(levels.bands) if abs(index - 8) > 1]
    assert max(others) < 30


@pytest.mark.parametrize(
    ("frequency", "expected_band"), [(110.0, 0), (250.0, 3), (3000.0, 12), (7000.0, 15)]
)
def test_low_and_high_tones_land_in_their_bands(frequency: float, expected_band: int) -> None:
    levels = measure_levels(_sine(frequency, 0.5), _SAMPLE_RATE)

    loudest = max(range(LEVEL_BAND_COUNT), key=lambda index: levels.bands[index])
    assert abs(loudest - expected_band) <= 1


def test_louder_sound_measures_higher() -> None:
    quiet = measure_levels(_sine(1000.0, 0.01), _SAMPLE_RATE)
    loud = measure_levels(_sine(1000.0, 0.5), _SAMPLE_RATE)

    assert 0 < quiet.overall < loud.overall <= LEVEL_MAX
    assert quiet.bands[8] < loud.bands[8]


def test_full_scale_sound_stays_within_range() -> None:
    square = (np.where(np.arange(_SAMPLES) % 16 < 8, 32767, -32768)).astype("<i2").tobytes()

    levels = measure_levels(square, _SAMPLE_RATE)

    assert levels.overall == LEVEL_MAX
    assert all(0 <= band <= LEVEL_MAX for band in levels.bands)


def test_same_tone_measures_the_same_at_another_sample_rate() -> None:
    at_16k = measure_levels(_sine(1000.0, 0.5), _SAMPLE_RATE)
    at_24k = measure_levels(_sine(1000.0, 0.5, sample_rate=24_000), 24_000)

    assert at_16k.overall == at_24k.overall
    assert abs(at_16k.bands[8] - at_24k.bands[8]) <= 3


def test_bands_stop_at_half_the_sample_rate() -> None:
    edges = band_edges(8_000)

    assert len(edges) == LEVEL_BAND_COUNT + 1
    assert edges[0] == pytest.approx(100.0)
    assert edges[-1] == pytest.approx(4_000.0)
    assert edges == sorted(edges)


def test_level_stream_measures_once_per_interval() -> None:
    stream = LevelStream(_SAMPLE_RATE)
    tone = _sine(1000.0, 0.5)
    half = len(tone) // 2

    first = stream.add(tone[:half])
    second = stream.add(tone[half:])
    third = stream.add(tone[:half])

    assert first is None
    assert second is not None
    assert second.bands[8] > 200
    assert third is None


def test_level_stream_forgets_cleared_audio() -> None:
    stream = LevelStream(_SAMPLE_RATE)
    tone = _sine(1000.0, 0.5)

    stream.add(tone[: len(tone) - 2])
    stream.clear()

    assert stream.add(tone[:2]) is None
