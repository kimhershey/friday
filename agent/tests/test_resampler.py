"""
@file test_resampler.py
@description 소리(HST-AUD-03) — 이어지는 소리의 표본 주파수를 토막마다 끊김 없이 바꾸는지 확인합니다.
@module agent.tests.test_resampler
"""

import numpy as np
import numpy.typing as npt
import pytest

from agent.audio.resampler import StreamResampler


def _tone(frequency: float, rate: int, seconds: float) -> npt.NDArray[np.float32]:
    time = np.arange(int(rate * seconds)) / rate
    return np.sin(2 * np.pi * frequency * time).astype(np.float32)


def _feed_in_chunks(
    resampler: StreamResampler, samples: npt.NDArray[np.float32], chunk: int
) -> npt.NDArray[np.float32]:
    parts = [
        resampler.feed(samples[start : start + chunk]) for start in range(0, len(samples), chunk)
    ]
    return np.concatenate(parts)


def _peak_frequency(samples: npt.NDArray[np.float32], rate: int) -> float:
    spectrum = np.abs(np.fft.rfft(samples * np.hanning(len(samples))))
    return float(np.fft.rfftfreq(len(samples), 1 / rate)[int(np.argmax(spectrum))])


def test_the_same_rate_passes_the_sound_through() -> None:
    samples = _tone(440, 16000, 0.1)

    assert StreamResampler(16000, 16000).feed(samples) is samples


@pytest.mark.parametrize("chunk", [1, 7, 160, 441, 1024])
def test_chunks_join_without_a_seam(chunk: int) -> None:
    samples = _tone(1000, 24000, 1.0)

    whole = StreamResampler(24000, 16000).feed(samples)
    joined = _feed_in_chunks(StreamResampler(24000, 16000), samples, chunk)

    # 어떻게 잘라 넣어도 한 번에 넣은 것과 같은 소리가 나옵니다.
    assert len(joined) == len(whole)
    assert np.allclose(joined, whole, atol=1e-4)


@pytest.mark.parametrize(("from_rate", "to_rate"), [(24000, 16000), (44100, 16000), (8000, 16000)])
def test_the_length_and_the_pitch_follow_the_new_rate(from_rate: int, to_rate: int) -> None:
    samples = _tone(1000, from_rate, 2.0)

    output = _feed_in_chunks(StreamResampler(from_rate, to_rate), samples, 512)

    assert abs(len(output) - 2 * to_rate) <= 2
    assert abs(_peak_frequency(output[to_rate // 2 :], to_rate) - 1000) < 5
    # 소리의 크기는 그대로입니다.
    assert 0.9 < float(np.max(np.abs(output[to_rate // 2 :]))) < 1.05


def test_sounds_above_the_new_range_are_filtered_out() -> None:
    # 16kHz로는 담을 수 없는 10kHz의 소리는 낮은 소리로 접혀 들어오지 않게 걸러 냅니다.
    samples = _tone(10000, 24000, 1.0)

    output = _feed_in_chunks(StreamResampler(24000, 16000), samples, 512)

    assert float(np.max(np.abs(output[1000:]))) < 0.05


def test_an_empty_chunk_changes_nothing() -> None:
    resampler = StreamResampler(24000, 16000)
    samples = _tone(1000, 24000, 0.5)

    first = resampler.feed(samples[:6000])
    empty = resampler.feed(samples[:0])
    second = resampler.feed(samples[6000:])

    whole = StreamResampler(24000, 16000).feed(samples)
    assert len(empty) == 0
    assert np.allclose(np.concatenate([first, second]), whole, atol=1e-4)
