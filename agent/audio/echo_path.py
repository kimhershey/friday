"""
@file echo_path.py
@description 소리(HST-AUD-03) — 스피커로 나가는 소리와 마이크로 들어오는 소리를 반향 제거 엔진에 맞는 꼴로 넘깁니다.
@module agent.audio.echo_path

반향 제거 엔진은 10ms짜리 토막만 받고, 스피커 쪽의 소리가 마이크 쪽과 같은 빠르기로 끊김 없이 들어와야 잘 지웁니다.
여기서 그 조건을 맞춥니다. 장치는 다루지 않고 계산과 순서만 맡습니다.
- 마이크의 토막을 10ms로 다시 잘라 엔진에 넘기고, 받은 길이만큼 돌려줍니다(10ms 늦어집니다).
- 스피커의 소리는 마이크의 표본 주파수로 바꿔 10ms씩 넘깁니다. 스피커가 여럿이면 하나로 섞습니다.
- 스피커가 조용한 동안에는 조용한 토막을 대신 넘겨, 엔진이 스피커 쪽의 흐름을 놓치지 않게 합니다.
소리 장치의 스레드 두 개(마이크, 스피커)에서 불리므로 자물쇠 하나로 차례를 세웁니다.
"""

import logging
import threading

import numpy as np
import numpy.typing as npt

from agent.audio.ports import EchoEngine
from agent.audio.resampler import StreamResampler

logger = logging.getLogger(__name__)

# 반향 제거 엔진이 받는 소리의 꼴: 16kHz, 10ms(160표본), 16비트 한 채널.
ECHO_SAMPLE_RATE = 16000
ECHO_FRAME_SAMPLES = 160

_SAMPLE_BYTES = 2
_FRAME_BYTES = ECHO_FRAME_SAMPLES * _SAMPLE_BYTES
_SILENT_FRAME = bytes(_FRAME_BYTES)
_PCM_SCALE = 32768.0
# 박자를 맞추지 않는 스피커의 소리를 섞으려고 들고 있는 길이의 한도(표본 수, 0.5초).
_PENDING_LIMIT = ECHO_SAMPLE_RATE // 2

type Mix = npt.NDArray[np.float32]


class PlaybackTap:
    """스피커 흐름 하나가 내는 소리를 반향 제거 쪽에 알리는 꼭지."""

    def __init__(self, path: "EchoPath", sample_rate: int) -> None:
        """
        @param path: 소리를 넘길 곳
        @param sample_rate: 이 스피커 흐름의 표본 주파수(Hz)
        """
        self._path = path
        self._resampler = StreamResampler(sample_rate, ECHO_SAMPLE_RATE)
        self.pending: Mix = np.zeros(0, dtype=np.float32)
        self.is_closed = False

    def push(self, audio: bytes) -> None:
        """
        장치로 넘어가는 소리를 알립니다. 스피커의 스레드에서 불립니다.

        @param audio: 16비트 한 채널 PCM
        """
        if self.is_closed or len(audio) < _SAMPLE_BYTES:
            return
        samples = np.frombuffer(audio, dtype="<i2").astype(np.float32) / _PCM_SCALE
        self._path.hear(self, self._resampler.feed(samples))

    def close(self) -> None:
        """흐름이 멈췄음을 알립니다. 여러 번 불러도 됩니다."""
        self.is_closed = True
        self._path.forget(self)


class EchoPath:
    """마이크와 스피커의 소리를 반향 제거 엔진에 넘기는 길."""

    def __init__(
        self,
        engine: EchoEngine,
        *,
        idle_frames: int = 30,
        stalled_frames: int = 50,
    ) -> None:
        """
        @param engine: 반향 제거 엔진
        @param idle_frames: 스피커의 소리가 이만큼(10ms 단위) 오지 않으면 조용한 토막을 대신 넘깁니다.
        @param stalled_frames: 마이크의 소리가 이만큼 오지 않으면 스피커의 소리를 넘기지 않습니다.
        """
        self._engine = engine
        self._idle_frames = idle_frames
        self._stalled_frames = stalled_frames
        self._lock = threading.Lock()
        self._is_broken = False
        # 마이크 쪽: 10ms가 되기를 기다리는 소리와, 엔진을 지나 돌려줄 소리. 처음에 10ms를 채워 둬 늘 모자라지 않습니다.
        self._capture_in = bytearray()
        self._capture_out = bytearray(_SILENT_FRAME)
        # 스피커 쪽: 10ms가 되기를 기다리는 소리와, 박자를 맞추는 꼭지, 섞일 차례를 기다리는 꼭지들.
        self._render_in: Mix = np.zeros(0, dtype=np.float32)
        self._clock: PlaybackTap | None = None
        self._others: list[PlaybackTap] = []
        # 서로의 흐름이 살아 있는지 세는 값(10ms 단위).
        self._captures_since_render = idle_frames + 1
        self._renders_since_capture = 0

    def open_playback(self, sample_rate: int) -> PlaybackTap:
        """
        스피커 흐름 하나의 꼭지를 만듭니다.

        @param sample_rate: 그 흐름의 표본 주파수(Hz)
        @returns: 꼭지. 흐름이 멈추면 닫습니다.
        """
        return PlaybackTap(self, sample_rate)

    def reset_capture(self) -> None:
        """마이크의 흐름을 새로 열 때, 앞 흐름에서 남은 소리를 버립니다."""
        with self._lock:
            self._capture_in.clear()
            self._capture_out = bytearray(_SILENT_FRAME)

    def clean(self, audio: bytes) -> bytes:
        """
        마이크 소리에서 스피커로 낸 소리를 지웁니다. 마이크의 스레드에서 불립니다.

        @param audio: 마이크의 소리(16kHz, 16비트 한 채널 PCM)
        @returns: 같은 길이의 소리. 엔진이 말썽이면 받은 그대로
        """
        with self._lock:
            if self._is_broken:
                return audio
            try:
                return self._clean(audio)
            except Exception:
                self._break()
                return audio

    def hear(self, tap: PlaybackTap, samples: Mix) -> None:
        """
        스피커로 나가는 소리를 받습니다. 꼭지가 부릅니다.

        @param tap: 소리를 낸 꼭지
        @param samples: 16kHz로 바꾼 소리(-1~1)
        """
        with self._lock:
            if self._is_broken or tap.is_closed:
                return
            try:
                self._hear(tap, samples)
            except Exception:
                self._break()

    def forget(self, tap: PlaybackTap) -> None:
        """멈춘 꼭지를 잊습니다. 꼭지가 부릅니다."""
        with self._lock:
            if self._clock is tap:
                self._clock = None
            if tap in self._others:
                self._others.remove(tap)

    def _clean(self, audio: bytes) -> bytes:
        self._capture_in.extend(audio)
        while len(self._capture_in) >= _FRAME_BYTES:
            frame = bytes(self._capture_in[:_FRAME_BYTES])
            del self._capture_in[:_FRAME_BYTES]
            # 스피커가 조용한 동안에는 조용한 토막을 대신 넘겨 스피커 쪽의 흐름을 잇습니다.
            self._captures_since_render += 1
            if self._captures_since_render > self._idle_frames:
                self._engine.render(_SILENT_FRAME)
            self._renders_since_capture = 0
            self._capture_out.extend(self._engine.capture(frame))
        cleaned = bytes(self._capture_out[: len(audio)])
        del self._capture_out[: len(audio)]
        return cleaned

    def _hear(self, tap: PlaybackTap, samples: Mix) -> None:
        # 1) 박자를 맞추는 꼭지를 정합니다. 없거나 한동안 소리가 없었으면 이 꼭지가 맡습니다.
        is_clock_idle = self._captures_since_render > self._idle_frames
        if (
            self._clock is None
            or self._clock.is_closed
            or (self._clock is not tap and is_clock_idle)
        ):
            self._take_clock(tap)

        # 2) 다른 꼭지의 소리는 들고 있다가, 박자를 맞추는 꼭지의 소리가 올 때 섞습니다.
        if self._clock is not tap:
            if tap not in self._others:
                self._others.append(tap)
            tap.pending = np.concatenate([tap.pending, samples])[-_PENDING_LIMIT:]
            return
        mixed = samples.copy()
        for other in self._others:
            taken = other.pending[: len(mixed)]
            mixed[: len(taken)] += taken
            other.pending = other.pending[len(taken) :]

        # 3) 10ms씩 엔진에 넘깁니다. 마이크가 멈춰 있으면 쌓이지 않게 버립니다.
        self._render_in = np.concatenate([self._render_in, mixed])
        while len(self._render_in) >= ECHO_FRAME_SAMPLES:
            frame = self._render_in[:ECHO_FRAME_SAMPLES]
            self._render_in = self._render_in[ECHO_FRAME_SAMPLES:]
            self._captures_since_render = 0
            if self._renders_since_capture >= self._stalled_frames:
                continue
            self._renders_since_capture += 1
            pcm = np.clip(frame * _PCM_SCALE, -_PCM_SCALE, _PCM_SCALE - 1).astype("<i2")
            self._engine.render(pcm.tobytes())

    def _take_clock(self, tap: PlaybackTap) -> None:
        """이 꼭지가 박자를 맞추게 합니다. 들고 있던 소리는 때가 지났으므로 버립니다."""
        self._clock = tap
        if tap in self._others:
            self._others.remove(tap)
        tap.pending = np.zeros(0, dtype=np.float32)
        self._render_in = np.zeros(0, dtype=np.float32)

    def _break(self) -> None:
        """엔진이 말썽이면 그 뒤로는 소리를 그대로 넘깁니다. 음성 대화는 반향 제거 없이 이어집니다."""
        self._is_broken = True
        logger.exception("반향 제거가 멈췄습니다. 마이크의 소리를 그대로 씁니다.")
