"""
@file sound_ducking.py
@description 소리(HST-AUD-04) — 프라이데이가 말하는 동안 다른 프로그램의 소리를 낮추고, 끝나면 되돌립니다(VR-17).
@module agent.audio.sound_ducking

말을 시작하면 지금 소리를 내고 있는 다른 프로그램의 음량을 정해 둔 비율로 낮춥니다. 말이 끝나면
조금 기다렸다가 되돌립니다(말이 곧바로 이어질 때 음량이 오르내리지 않게 하려는 틈입니다).

Windows는 프로그램마다의 음량을 기억합니다. 그래서 낮춘 값을 파일에 적어 두고, 낮춘 채로 에이전트가
꺼졌거나 그 프로그램이 꺼졌으면 다음에 되돌립니다. 그 사이에 사용자가 음량을 손으로 바꿨으면
(낮춰 둔 값과 다르면) 건드리지 않습니다.
"""

import asyncio
import logging
import time
from collections.abc import Callable, Coroutine, Mapping
from dataclasses import dataclass
from typing import Any, Protocol

from agent.audio.ports import ProgramVolumes

logger = logging.getLogger(__name__)

# 읽은 음량이 낮춰 둔 값과 이만큼 안에서 같으면 그대로라고 봅니다(운영체제가 값을 조금 다르게 돌려줍니다).
_SAME_VOLUME = 0.005
# 꺼진 프로그램의 낮춘 값을 이만큼 기억합니다. 그 안에 다시 켜지면 되돌립니다.
_KEEP_SECONDS = 7 * 24 * 60 * 60


@dataclass(frozen=True)
class DuckedVolume:
    """
    낮춰 둔 음량 하나.

    @param original: 낮추기 전의 음량(0~1)
    @param lowered: 낮춰 둔 음량(0~1)
    @param at: 낮춘 때(유닉스 시각, 초)
    """

    original: float
    lowered: float
    at: float


class DuckingMemory(Protocol):
    """낮춰 둔 음량을 적어 두는 곳. 부르는 동안 스레드를 붙잡습니다."""

    def load(self) -> dict[str, DuckedVolume]:
        """적어 둔 것을 읽습니다. 없거나 읽지 못하면 빈 값입니다."""
        ...

    def save(self, volumes: Mapping[str, DuckedVolume]) -> None:
        """
        적어 둔 것을 통째로 바꿉니다.

        @raises OSError: 적지 못했을 때
        """
        ...


class SoundDucker:
    """프라이데이가 말하는 동안 다른 프로그램의 소리를 낮추는 처리기."""

    def __init__(
        self,
        volumes: ProgramVolumes,
        memory: DuckingMemory,
        *,
        ratio: float,
        restore_delay_seconds: float,
        is_enabled: bool = True,
        now: Callable[[], float] = time.time,
    ) -> None:
        """
        @param volumes: 다른 프로그램들의 음량
        @param memory: 낮춰 둔 음량을 적어 두는 곳
        @param ratio: 낮춘 동안의 음량(원래 음량에 곱하는 값, 0 이상 1 미만)
        @param restore_delay_seconds: 말이 끝난 뒤 되돌리기까지 두는 틈(초)
        @param is_enabled: 처음에 켜 둘지. 꺼 두면 `set_enabled`로 켤 때까지 낮추지 않습니다.
        @param now: 지금의 유닉스 시각을 내주는 함수
        """
        self._volumes = volumes
        self._memory = memory
        self._ratio = ratio
        self._restore_delay_seconds = restore_delay_seconds
        self._is_enabled = is_enabled
        self._now = now
        # 낮춰 두고 아직 되돌리지 못한 음량. 처음 쓸 때 적어 둔 것을 읽어 옵니다.
        self._ducked: dict[str, DuckedVolume] | None = None
        self._is_speaking = False
        # 말이 시작하거나 끝날 때마다 올립니다. 기다리던 되돌리기가 제 차례인지 가리는 데 씁니다.
        self._turn = 0
        # 음량을 읽고 바꾸는 일은 한 번에 하나만 합니다.
        self._lock = asyncio.Lock()
        self._tasks: set[asyncio.Task[None]] = set()

    @property
    def is_enabled(self) -> bool:
        """말하는 동안 다른 소리를 낮추도록 켜져 있는지."""
        return self._is_enabled

    def set_enabled(self, is_enabled: bool) -> None:
        """
        다른 소리를 낮출지를 바꿉니다. 끄면 낮춰 둔 음량을 바로 되돌리고, 켜면 다음 말부터 낮춥니다.

        @param is_enabled: 낮출지
        """
        if is_enabled == self._is_enabled:
            return
        self._is_enabled = is_enabled
        if is_enabled:
            return
        # 지금 낮춰 둔 것이 있으면 기다리지 않고 되돌립니다.
        self._is_speaking = False
        self._turn += 1
        self._spawn(self._restore_later(self._turn, delay_seconds=0))

    def speech_started(self) -> None:
        """프라이데이가 소리를 내기 시작했습니다. 다른 소리를 낮춥니다."""
        if not self._is_enabled:
            return
        self._is_speaking = True
        self._turn += 1
        self._spawn(self._lower_now())

    def speech_ended(self) -> None:
        """프라이데이의 소리가 그쳤습니다. 조금 뒤에 다른 소리를 되돌립니다."""
        if not self._is_enabled:
            return
        self._is_speaking = False
        self._turn += 1
        self._spawn(self._restore_later(self._turn, delay_seconds=self._restore_delay_seconds))

    async def recover(self) -> None:
        """낮춘 채로 남은 음량이 있으면 되돌립니다. 에이전트를 띄울 때 부릅니다."""
        async with self._lock:
            if self._is_speaking:
                return
            await self._in_thread(self._restore)

    async def aclose(self) -> None:
        """하던 일을 마치고, 낮춰 둔 음량을 기다리지 않고 되돌립니다. 에이전트를 내릴 때 부릅니다."""
        # 1) 기다리던 되돌리기는 그만두고, 음량을 바꾸던 일은 끝나기를 기다립니다.
        self._is_speaking = False
        self._turn += 1
        tasks = list(self._tasks)
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)

        # 2) 바로 되돌립니다.
        async with self._lock:
            await self._in_thread(self._restore)

    def _spawn(self, work: Coroutine[Any, Any, None]) -> None:
        task = asyncio.create_task(work)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def _lower_now(self) -> None:
        async with self._lock:
            # 차례를 기다리는 사이에 말이 끝났으면 낮추지 않습니다.
            if not self._is_speaking:
                return
            await self._in_thread(self._lower)

    async def _restore_later(self, turn: int, *, delay_seconds: float) -> None:
        await asyncio.sleep(delay_seconds)
        async with self._lock:
            # 기다리는 사이에 말이 이어졌으면 낮춘 채로 둡니다.
            if self._is_speaking or turn != self._turn:
                return
            await self._in_thread(self._restore)

    async def _in_thread(self, work: Callable[[], None]) -> None:
        """음량을 다루는 일을 스레드에서 합니다. 실패해도 말하기는 이어 가도록 적어 두기만 합니다."""
        try:
            await asyncio.to_thread(work)
        except OSError:
            logger.warning("다른 프로그램의 음량을 바꾸지 못했습니다.", exc_info=True)

    def _known(self) -> dict[str, DuckedVolume]:
        if self._ducked is None:
            self._ducked = dict(self._memory.load())
        return self._ducked

    def _lower(self) -> None:
        """지금 소리를 내고 있는 다른 프로그램의 음량을 낮춥니다."""
        ducked = dict(self._known())
        targets: dict[str, float] = {}

        # 1) 낮출 프로그램을 고릅니다.
        for sound in self._volumes.read():
            if not sound.is_playing or sound.volume <= 0:
                continue
            known = ducked.get(sound.key)
            # 이미 낮춰 둔 프로그램은 다시 낮추지 않고, 원래 음량도 그대로 기억합니다.
            if known is not None and _is_same(sound.volume, known.lowered):
                continue
            lowered = sound.volume * self._ratio
            targets[sound.key] = lowered
            ducked[sound.key] = DuckedVolume(original=sound.volume, lowered=lowered, at=self._now())
        if not targets:
            return

        # 2) 먼저 적어 두고 낮춥니다. 낮춘 직후에 꺼져도 다음에 되돌릴 수 있습니다.
        self._memory.save(ducked)
        self._ducked = ducked
        self._volumes.write(targets)

    def _restore(self) -> None:
        """낮춰 둔 음량을 되돌립니다. 사용자가 그 사이에 바꾼 음량은 건드리지 않습니다."""
        ducked = self._known()
        if not ducked:
            return
        sounds = {sound.key: sound for sound in self._volumes.read()}
        targets: dict[str, float] = {}
        remaining: dict[str, DuckedVolume] = {}

        # 1) 프로그램마다 되돌릴지, 다음으로 미룰지, 잊을지를 가립니다.
        for key, entry in ducked.items():
            sound = sounds.get(key)
            if sound is None:
                # 프로그램이 꺼져 있습니다. 다시 켜졌을 때 되돌리도록 얼마 동안 기억합니다.
                if self._now() - entry.at < _KEEP_SECONDS:
                    remaining[key] = entry
                continue
            if _is_same(sound.volume, entry.lowered):
                targets[key] = entry.original

        # 2) 되돌리고, 남은 것만 적어 둡니다.
        if targets:
            self._volumes.write(targets)
        self._ducked = remaining
        self._memory.save(remaining)


def _is_same(volume: float, other: float) -> bool:
    """두 음량이 같다고 볼 만큼 가까운지."""
    return abs(volume - other) <= _SAME_VOLUME
