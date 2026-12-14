"""
@file voice_fakes.py
@description 음성 대화 테스트가 쓰는 가짜 마이크, 스피커, 감지기, 백엔드 연결입니다.
@module agent.tests.voice_fakes

가짜 감지기는 토막의 내용으로 가립니다. 호출어 토막, 말소리 토막, 조용한 토막을 정해 두고 씁니다.
"""

import asyncio
from collections.abc import Callable

from pydantic import BaseModel

from agent.audio.ports import AudioDeviceError
from agent.link.ports import LinkClosedError
from agent.wake.ports import WakeHit

SAMPLE_RATE = 16_000
# 토막 하나는 500표본(1/32초)입니다. 시간 값을 이 배수로 두면 셈이 딱 떨어집니다.
FRAME_SAMPLES = 500
FRAME_SECONDS = FRAME_SAMPLES / SAMPLE_RATE
SILENCE_FRAME = bytes(FRAME_SAMPLES * 2)
WAKE_FRAME = b"\x57\x57" * FRAME_SAMPLES


def speech_frame(mark: int = 1) -> bytes:
    """
    말소리 토막을 만듭니다.

    @param mark: 토막을 서로 가리기 위한 값(1~127)
    @returns: 말소리로 판정되는 PCM 토막
    """
    return bytes([mark, 0x20]) * FRAME_SAMPLES


async def until(condition: Callable[[], bool], timeout_seconds: float = 2.0) -> None:
    """조건이 참이 될 때까지 짧게 기다립니다."""
    async with asyncio.timeout(timeout_seconds):
        while not condition():
            await asyncio.sleep(0.002)


class FakeMicrophone:
    """테스트가 넣어 준 토막을 차례로 내주는 가짜 마이크."""

    def __init__(self) -> None:
        self.sample_rate = SAMPLE_RATE
        self._frames: asyncio.Queue[bytes | AudioDeviceError] = asyncio.Queue()
        self._is_reading = False

    async def read(self) -> bytes:
        # 앞서 내준 토막의 처리가 끝났음을 표시합니다.
        if self._is_reading:
            self._frames.task_done()
        self._is_reading = False
        item = await self._frames.get()
        self._is_reading = True
        if isinstance(item, AudioDeviceError):
            raise item
        return item

    def feed(self, *frames: bytes) -> None:
        """토막을 넣습니다."""
        for frame in frames:
            self._frames.put_nowait(frame)

    def fail(self) -> None:
        """다음 읽기에서 장치 오류가 나게 합니다."""
        self._frames.put_nowait(AudioDeviceError("시험용 오류"))

    async def hear(self, *frames: bytes) -> None:
        """토막을 넣고, 모두 처리될 때까지 기다립니다."""
        self.feed(*frames)
        async with asyncio.timeout(2.0):
            await self._frames.join()


class FakeSpeaker:
    """낸 소리를 기억하는 가짜 스피커. 붙잡아 두면 소리가 나는 데 시간이 걸리는 상황을 흉내 냅니다."""

    def __init__(self) -> None:
        self.played: list[tuple[bytes, int]] = []
        self.flush_count = 0
        self.stop_count = 0
        self._is_held = False
        self._released = asyncio.Event()
        # 켜 두면 소리를 낼 때마다 장치 오류가 납니다.
        self.is_broken = False

    async def play(self, audio: bytes, sample_rate: int) -> None:
        if self.is_broken:
            raise AudioDeviceError("시험용 오류")
        self.played.append((audio, sample_rate))
        await self._wait_if_held()

    async def flush(self) -> None:
        self.flush_count += 1
        await self._wait_if_held()

    async def stop(self) -> None:
        self.stop_count += 1
        self._released.set()

    def hold(self) -> None:
        """이제부터 소리 하나를 낼 때마다 놓아줄 때까지 기다리게 합니다."""
        self._is_held = True

    def release(self) -> None:
        """붙잡아 둔 것을 풀고 그 뒤로는 기다리지 않게 합니다."""
        self._is_held = False
        self._released.set()

    def played_audio(self) -> bytes:
        """지금까지 낸 소리를 이어 붙인 것."""
        return b"".join(audio for audio, _rate in self.played)

    async def _wait_if_held(self) -> None:
        if not self._is_held:
            return
        self._released.clear()
        await self._released.wait()


class FakeWakeWord:
    """호출어 토막을 받으면 호출어를 들었다고 하는 가짜 감지기."""

    def __init__(self) -> None:
        self.frame_count = 0
        self.reset_count = 0
        self.is_ready = True

    def detect(self, frame: bytes) -> WakeHit | None:
        self.frame_count += 1
        if frame != WAKE_FRAME:
            return None
        return WakeHit()

    def reset(self) -> None:
        self.reset_count += 1


class FakeSpeechDetector:
    """조용한 토막이 아니면 말소리라고 하는 가짜 감지기."""

    def __init__(self) -> None:
        self.frame_count = 0

    def is_speech(self, frame: bytes) -> bool:
        self.frame_count += 1
        return frame != SILENCE_FRAME

    def reset(self) -> None:
        return None


class FakeLink:
    """보낸 메시지를 기억하는 가짜 백엔드 연결."""

    def __init__(self) -> None:
        self.is_connected = True
        self.sent: list[tuple[str, BaseModel]] = []

    async def send(self, kind: str, payload: BaseModel, *, reply_to: str | None = None) -> None:
        if not self.is_connected:
            raise LinkClosedError
        self.sent.append((kind, payload))

    def kinds(self, *, skip: frozenset[str] = frozenset()) -> list[str]:
        """
        보낸 메시지의 종류를 차례대로 돌려줍니다.

        @param skip: 빼고 볼 종류
        """
        return [kind for kind, _payload in self.sent if kind not in skip]

    def payloads(self, kind: str) -> list[BaseModel]:
        """그 종류로 보낸 내용을 차례대로 돌려줍니다."""
        return [payload for sent_kind, payload in self.sent if sent_kind == kind]

    def clear(self) -> None:
        """지금까지 보낸 것을 잊습니다."""
        self.sent.clear()
