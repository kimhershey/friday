"""
@file resampler.py
@description 소리(HST-AUD-03) — 이어지는 소리의 표본 주파수를 토막마다 끊김 없이 바꿉니다. 계산만 합니다.
@module agent.audio.resampler

스피커로 나가는 소리를 마이크의 표본 주파수에 맞출 때 씁니다. 반향 제거가 견줄 소리라서 듣기 좋은 품질까지는
필요 없고, 토막의 경계에서 시간이 어긋나지 않는 것이 중요합니다. 낮출 때는 접혀 들어올 높은 소리를 먼저 걸러 냅니다.
"""

import numpy as np
import numpy.typing as npt

# 높은 소리를 걸러 내는 필터의 길이(표본 수, 홀수)와 남기는 대역(새 표본 주파수의 절반에 대한 비율).
_FILTER_TAPS = 33
_PASS_RATIO = 0.9

type Samples = npt.NDArray[np.float32]


def _low_pass(from_rate: int, to_rate: int) -> Samples:
    """새 표본 주파수가 담을 수 있는 소리만 남기는 필터의 계수를 만듭니다."""
    cutoff = _PASS_RATIO * to_rate / from_rate / 2
    index = np.arange(_FILTER_TAPS) - (_FILTER_TAPS - 1) / 2
    taps = 2 * cutoff * np.sinc(2 * cutoff * index) * np.hamming(_FILTER_TAPS)
    return np.asarray(taps / np.sum(taps), dtype=np.float32)


class StreamResampler:
    """이어지는 소리의 표본 주파수를 바꿉니다. 토막을 차례로 넣으면 이어진 소리가 나옵니다."""

    def __init__(self, from_rate: int, to_rate: int) -> None:
        """
        @param from_rate: 들어오는 소리의 표본 주파수(Hz)
        @param to_rate: 내줄 소리의 표본 주파수(Hz)
        """
        self._is_same = from_rate == to_rate
        self._step = from_rate / to_rate
        self._taps = _low_pass(from_rate, to_rate) if from_rate > to_rate else None
        # 필터가 토막의 경계를 넘어 보도록 앞 토막의 끝을 들고 있습니다.
        self._history = np.zeros(_FILTER_TAPS - 1, dtype=np.float32)
        # 다음에 낼 표본의 자리(지금 토막의 첫 표본이 0)와, 앞 토막의 마지막 표본.
        self._position = 0.0
        self._last = np.float32(0.0)

    def feed(self, samples: Samples) -> Samples:
        """
        소리 한 토막을 넣고, 바꾼 소리를 받습니다.

        @param samples: 들어오는 표본 주파수의 소리
        @returns: 내줄 표본 주파수의 소리. 길이는 토막마다 조금씩 다를 수 있습니다.
        """
        if self._is_same or len(samples) == 0:
            return samples

        # 1) 낮출 때는 접혀 들어올 높은 소리를 걸러 냅니다.
        filtered = samples
        if self._taps is not None:
            joined = np.concatenate([self._history, samples])
            filtered = np.convolve(joined, self._taps, mode="valid").astype(np.float32)
            self._history = joined[-(_FILTER_TAPS - 1) :]

        # 2) 새 표본의 자리마다 양옆의 표본 사이를 곧게 이어 값을 읽습니다.
        length = len(filtered)
        last_index = length - 1
        count = 0
        if self._position <= last_index:
            count = int((last_index - self._position) // self._step) + 1
        positions = self._position + self._step * np.arange(count)
        extended = np.concatenate([[self._last], filtered])
        output: Samples = np.asarray(
            np.interp(positions + 1, np.arange(length + 1), extended), dtype=np.float32
        )

        # 3) 다음 토막에서 이어 가도록 자리를 넘깁니다.
        self._position = self._position + self._step * count - length
        self._last = filtered[-1]
        return output
