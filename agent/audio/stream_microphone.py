"""
@file stream_microphone.py
@description 소리(HST-AUD-01) — 소리 장치의 흐름에서 마이크의 토막을 받아 내주는 마이크입니다.
@module agent.audio.stream_microphone

장치의 스레드가 준 토막을 대기열에 넣어 두고, `read`가 하나씩 꺼냅니다. 꺼내는 쪽이 늦으면
오래된 토막부터 버립니다(지금의 소리가 더 중요합니다). 토막이 한동안 오지 않으면 장치가
사라진 것으로 보고 흐름을 닫아, 다음 `read`에서 다시 엽니다(장치 바뀜).
"""

import asyncio
from collections import deque

from agent.audio.level_meter import peak_level
from agent.audio.ports import AudioDeviceError
from agent.audio.sound_streams import SoundStream, SoundStreams

# 꺼내는 쪽이 늦을 때 들고 있는 가장 긴 소리(초).
_BACKLOG_SECONDS = 2.0
# 마이크로 들어오는 소리의 크기를 볼 때 돌아보는 길이(초).
_LEVEL_SECONDS = 1.0


class StreamMicrophone:
    """
    소리 흐름으로 듣는 마이크(`Microphone`의 구현).

    @param streams: 소리 흐름을 여는 구현
    @param sample_rate: 표본 주파수(Hz)
    @param frame_samples: 토막 하나의 표본 수
    @param stall_seconds: 토막이 이만큼 오지 않으면 장치가 사라진 것으로 봅니다.
    """

    def __init__(
        self,
        streams: SoundStreams,
        *,
        sample_rate: int,
        frame_samples: int,
        stall_seconds: float = 1.0,
    ) -> None:
        self._streams = streams
        self._sample_rate = sample_rate
        self._frame_samples = frame_samples
        self._stall_seconds = stall_seconds
        backlog_frames = max(1, int(_BACKLOG_SECONDS * sample_rate / frame_samples))
        self._frames: deque[bytes] = deque(maxlen=backlog_frames)
        self._has_frames = asyncio.Event()
        self._loop: asyncio.AbstractEventLoop | None = None
        self._stream: SoundStream | None = None
        # 방금 들어온 토막들의 크기. 마이크로 소리가 들어오는지 보일 때 씁니다.
        level_frames = max(1, int(_LEVEL_SECONDS * sample_rate / frame_samples))
        self._levels: deque[int] = deque(maxlen=level_frames)

    @property
    def sample_rate(self) -> int:
        """내주는 소리의 표본 주파수(Hz)."""
        return self._sample_rate

    @property
    def is_open(self) -> bool:
        """흐름이 열려 있는지."""
        return self._stream is not None

    @property
    def recent_level(self) -> int:
        """방금 1초쯤 사이에 들어온 가장 큰 소리(0~255). 들어온 것이 없으면 0."""
        return max(self._levels, default=0)

    def open(self) -> None:
        """
        흐름이 없으면 엽니다. 이벤트 루프 안에서 부릅니다.

        @raises AudioDeviceError: 장치를 열지 못했을 때
        """
        if self._stream is not None:
            return
        self._loop = asyncio.get_running_loop()
        self._frames.clear()
        self._has_frames.clear()
        self._stream = self._streams.open_input(
            sample_rate=self._sample_rate,
            frame_samples=self._frame_samples,
            on_audio=self._on_audio,
        )

    def restart(self) -> None:
        """
        열려 있는 흐름을 닫고 바로 다시 엽니다. 쓰는 장치를 바꿨을 때 부릅니다.

        열려 있지 않았으면 아무것도 하지 않습니다. 다음 `read`가 새 장치로 엽니다.

        @raises AudioDeviceError: 새 장치를 열지 못했을 때. 흐름은 닫힌 채로 남습니다.
        """
        if self._stream is None:
            return
        self.close()
        self.open()

    async def read(self) -> bytes:
        """
        소리 한 토막을 받습니다.

        @returns: PCM 소리
        @raises AudioDeviceError: 장치를 열지 못했거나, 토막이 한동안 오지 않을 때
        """
        # 1) 흐름이 없으면 엽니다.
        self.open()

        # 2) 토막을 기다립니다. 오지 않으면 장치가 사라진 것입니다.
        if not self._frames:
            self._has_frames.clear()
            try:
                async with asyncio.timeout(self._stall_seconds):
                    await self._has_frames.wait()
            except TimeoutError:
                self.close()
                raise AudioDeviceError("마이크에서 소리가 오지 않습니다") from None
        return self._frames.popleft()

    def close(self) -> None:
        """흐름을 닫습니다. 다음 `read`에서 다시 엽니다."""
        if self._stream is not None:
            self._stream.close()
            self._stream = None
        self._frames.clear()
        self._levels.clear()

    def _on_audio(self, frame: bytes) -> None:
        """장치의 스레드에서 불립니다. 토막을 이벤트 루프로 넘깁니다."""
        loop = self._loop
        if loop is None or loop.is_closed():
            return
        loop.call_soon_threadsafe(self._keep, frame)

    def _keep(self, frame: bytes) -> None:
        self._frames.append(frame)
        self._levels.append(peak_level(frame))
        self._has_frames.set()
