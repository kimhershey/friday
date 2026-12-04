"""
@file stream_speaker.py
@description 소리(HST-AUD-02) — 소리 장치의 흐름으로 소리를 내는 스피커입니다.
@module agent.audio.stream_speaker

낼 소리를 버퍼에 쌓아 두면 장치의 스레드가 필요한 만큼씩 가져갑니다.
- `play`는 버퍼에 남은 소리가 짧아질 때 돌아옵니다. 그래서 건넨 소리가 날 즈음에 돌아옵니다.
- `stop`은 버퍼를 비웁니다. 장치는 그다음부터 조용한 소리를 가져가므로 바로 조용해집니다.
- 표본 주파수가 다른 소리가 오면, 앞의 소리를 다 낸 뒤 흐름을 새로 엽니다.
- 낼 소리 없이 한동안 지나면 흐름을 멈춰 장치를 놓아줍니다. 열어 둔 소리 흐름은 PC가 스스로
  절전으로 들어가는 것을 막을 수 있습니다. 다음 `play`에서 다시 엽니다.
"""

import asyncio
import threading

from agent.audio.ports import AudioDeviceError
from agent.audio.sound_streams import SoundStream, SoundStreams

_PCM_SAMPLE_BYTES = 2
# 버퍼를 살피는 간격(초).
_POLL_SECONDS = 0.005


class StreamSpeaker:
    """
    소리 흐름으로 내는 스피커(`Speaker`의 구현).

    @param streams: 소리 흐름을 여는 구현
    @param lead_seconds: `play`는 버퍼에 남은 소리가 이 길이 이하가 되면 돌아옵니다.
    @param idle_close_seconds: 낼 소리 없이 이만큼 지나면 흐름을 멈춥니다. 장치를 붙들고 있지 않습니다.
    """

    def __init__(
        self,
        streams: SoundStreams,
        *,
        lead_seconds: float = 0.08,
        idle_close_seconds: float = 5.0,
    ) -> None:
        self._streams = streams
        self._lead_seconds = lead_seconds
        self._idle_close_seconds = idle_close_seconds
        self._lock = threading.Lock()
        self._buffer = bytearray()
        self._stream: SoundStream | None = None
        self._sample_rate = 0
        # `stop`을 부를 때마다 올립니다. 기다리던 `play`와 `flush`가 이 값이 바뀐 것을 보고 돌아옵니다.
        self._stop_count = 0
        self._idle_seconds = 0.0
        # 낼 소리가 없어 장치의 스레드가 흐름을 멈추기로 했는지. 그 뒤의 소리는 새 흐름으로 냅니다.
        self._is_finishing = False
        # 표본 주파수를 바꾸는 동안 다른 `play`가 끼어들지 않게 합니다.
        self._open_lock = asyncio.Lock()

    async def play(self, audio: bytes, sample_rate: int) -> None:
        """
        소리 한 토막을 냅니다.

        @param audio: PCM 소리
        @param sample_rate: 표본 주파수(Hz)
        @raises AudioDeviceError: 장치를 쓸 수 없을 때
        """
        stop_count = self._stop_count
        async with self._open_lock:
            # 1) 표본 주파수가 다르면 앞의 소리를 다 낸 뒤 흐름을 새로 엽니다.
            if self._stream is not None and sample_rate != self._sample_rate:
                await self._wait_until(0, stop_count)
                self._close()
            if stop_count != self._stop_count:
                return

            # 2) 버퍼에 쌓습니다. 흐름이 없거나 멈추는 중이면 새로 엽니다.
            if not self._append(audio):
                self._close()
                self._sample_rate = sample_rate
                self._is_finishing = False
                self._idle_seconds = 0.0
                self._buffer.extend(audio)
                try:
                    self._stream = self._streams.open_output(
                        sample_rate=sample_rate, on_render=self._render
                    )
                except AudioDeviceError:
                    # 내지 못한 소리가 다음에 열린 흐름으로 나가지 않게 버립니다.
                    self._buffer.clear()
                    raise

        # 3) 이 소리가 날 즈음까지 기다립니다.
        lead_bytes = int(self._lead_seconds * sample_rate) * _PCM_SAMPLE_BYTES
        await self._wait_until(lead_bytes, stop_count)

    async def flush(self) -> None:
        """건넨 소리가 모두 날 때까지 기다립니다."""
        await self._wait_until(0, self._stop_count)

    async def stop(self) -> None:
        """아직 나지 않은 소리를 버리고 바로 조용히 합니다."""
        with self._lock:
            self._buffer.clear()
            self._stop_count += 1

    def close(self) -> None:
        """흐름을 닫습니다. 다음 `play`에서 다시 엽니다."""
        with self._lock:
            self._buffer.clear()
            self._stop_count += 1
        self._close()

    def _append(self, audio: bytes) -> bool:
        """
        열려 있는 흐름의 버퍼에 소리를 쌓습니다.

        @returns: 쌓았으면 True. 흐름이 없거나 멈추는 중이라 쌓지 않았으면 False
        """
        with self._lock:
            if self._stream is None or self._is_finishing:
                return False
            self._buffer.extend(audio)
            self._idle_seconds = 0.0
            return True

    async def _wait_until(self, left_bytes: int, stop_count: int) -> None:
        """버퍼에 남은 소리가 정한 크기 이하가 되거나, 멈추라고 할 때까지 기다립니다."""
        while True:
            with self._lock:
                is_done = len(self._buffer) <= left_bytes or stop_count != self._stop_count
            if is_done:
                return
            stream = self._stream
            if stream is None or not stream.is_active:
                # 장치가 사라졌습니다. 남은 소리는 버립니다.
                self.close()
                raise AudioDeviceError("스피커로 소리를 낼 수 없습니다")
            await asyncio.sleep(_POLL_SECONDS)

    def _render(self, sample_count: int) -> bytes | None:
        """
        장치의 스레드에서 불립니다. 버퍼에서 필요한 만큼 꺼내고, 모자라면 조용한 소리로 채웁니다.

        @returns: 낼 소리. 낼 소리 없이 정해 둔 시간이 지났으면 None(흐름을 멈춤)
        """
        wanted = sample_count * _PCM_SAMPLE_BYTES
        with self._lock:
            if self._is_finishing:
                return None
            chunk = bytes(self._buffer[:wanted])
            del self._buffer[:wanted]
            if chunk:
                self._idle_seconds = 0.0
                return chunk + bytes(wanted - len(chunk))
            self._idle_seconds += sample_count / self._sample_rate
            if self._idle_seconds >= self._idle_close_seconds:
                self._is_finishing = True
                return None
        return bytes(wanted)

    def _close(self) -> None:
        if self._stream is not None:
            self._stream.close()
            self._stream = None
