"""
@file speech_player.py
@description 소리(HST-AUD-04) — 백엔드가 보낸 프라이데이의 음성을 받은 순서대로 이어서 재생합니다.
@module agent.audio.speech_player

음성은 문장 단위로 오고, 긴 문장은 여러 조각으로 나뉘어 옵니다. 문장을 내기 시작할 때마다
알려서 백엔드가 실제로 말한 데까지를 알게 합니다(VR-19). 멈추라고 하면 남은 소리를 버리고
바로 조용히 합니다(VO-05). 백엔드가 음성을 만들지 못해 그친 말하기는 안내음으로 끝냅니다(VR-18).
소리를 내기 시작한 때와 그친 때를 알려, 그동안 다른 프로그램의 소리를 낮출 수 있게 합니다(VR-17).
"""

import asyncio
import logging
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass
from typing import Protocol

from agent.audio.level_meter import Levels, measure_levels
from agent.audio.ports import AudioDeviceError, Speaker
from agent.audio.wake_tone import Tone
from shared.domain.voice import LEVEL_INTERVAL_SECONDS, PCM_SAMPLE_BYTES

logger = logging.getLogger(__name__)

# 멈춘 말하기의 식별 값을 이만큼 기억해, 뒤늦게 도착한 조각을 버립니다.
_STOPPED_MEMORY = 16


class PlaybackListener(Protocol):
    """재생의 진행을 받는 쪽."""

    async def playback_began(self, speech_id: str) -> None:
        """말하기 하나의 첫 소리를 내기 시작했습니다."""
        ...

    async def segment_started(self, speech_id: str, segment: int) -> None:
        """문장 하나의 소리를 내기 시작했습니다."""
        ...

    async def speaker_levels(self, levels: Levels) -> None:
        """방금 낸 소리의 크기입니다."""
        ...

    async def playback_finished(self, speech_id: str, *, is_completed: bool) -> None:
        """
        받은 음성을 모두 냈습니다.

        @param speech_id: 말하기의 식별 값
        @param is_completed: 끝까지 들려줬는지. 백엔드가 음성을 만들지 못해 그쳤거나 낼 소리가 없었으면 False
        """
        ...


class SpeakingWatcher(Protocol):
    """프라이데이의 소리가 나는 동안을 알고 싶은 쪽(VR-17). 부른 자리를 붙잡지 않아야 합니다."""

    def speech_started(self) -> None:
        """조용하다가 소리를 내기 시작했습니다."""
        ...

    def speech_ended(self) -> None:
        """내던 소리가 끝났거나 멈췄습니다."""
        ...


@dataclass(frozen=True)
class _Audio:
    """재생을 기다리는 소리 조각."""

    speech_id: str
    segment: int
    sample_rate: int
    audio: bytes


@dataclass(frozen=True)
class _End:
    """말하기 하나에 더 올 소리가 없다는 표시."""

    speech_id: str
    has_failed: bool


class SpeechPlayer:
    """음성 재생 대기열."""

    def __init__(
        self,
        speaker: Speaker,
        listener: PlaybackListener,
        *,
        failure_tone: Tone | None = None,
        watcher: SpeakingWatcher | None = None,
    ) -> None:
        """
        @param speaker: 스피커 출력
        @param listener: 재생의 진행을 받는 쪽
        @param failure_tone: 백엔드가 음성을 만들지 못했을 때 내는 안내음(VR-18). 없으면 내지 않습니다.
        @param watcher: 소리가 나는 동안을 알고 싶은 쪽(VR-17). 없으면 알리지 않습니다.
        """
        self._speaker = speaker
        self._listener = listener
        self._failure_tone = failure_tone
        self._watcher = watcher
        self._queue: deque[_Audio | _End] = deque()
        self._has_items = asyncio.Event()
        self._stopped: deque[str] = deque(maxlen=_STOPPED_MEMORY)
        # 소리를 내기 시작했고 아직 끝나지 않은 말하기와, 그 가운데 마지막으로 시작한 문장.
        self._current_id: str | None = None
        self._current_segment: int | None = None

    def add_audio(self, speech_id: str, segment: int, sample_rate: int, audio: bytes) -> None:
        """
        소리 조각 하나를 대기열에 넣습니다. 이미 멈춘 말하기의 조각은 버립니다.

        @param speech_id: 말하기의 식별 값
        @param segment: 문장의 번호
        @param sample_rate: 표본 주파수(Hz)
        @param audio: PCM 소리
        """
        self._put(_Audio(speech_id, segment, sample_rate, audio))

    def add_end(self, speech_id: str, *, has_failed: bool) -> None:
        """
        말하기 하나에 더 올 소리가 없음을 대기열에 넣습니다.

        @param speech_id: 말하기의 식별 값
        @param has_failed: 백엔드가 음성을 만들지 못해 도중에 그쳤는지
        """
        self._put(_End(speech_id, has_failed))

    async def stop(self, speech_id: str) -> bool:
        """
        말하기 하나의 재생을 멈추고 남은 소리를 버립니다.

        @param speech_id: 멈출 말하기의 식별 값
        @returns: 내고 있었거나 기다리던 소리가 있었으면 True
        """
        stopped = await self._stop_where(lambda item_id: item_id == speech_id)
        return bool(stopped)

    async def stop_all(self) -> list[str]:
        """
        모든 재생을 멈추고 남은 소리를 버립니다.

        @returns: 멈춘 말하기의 식별 값(내고 있던 것부터)
        """
        return await self._stop_where(lambda _item_id: True)

    async def run(self) -> None:
        """대기열의 소리를 차례로 냅니다. 취소될 때까지 돕니다."""
        while True:
            item = await self._take()
            try:
                if isinstance(item, _Audio):
                    await self._play(item)
                else:
                    await self._finish(item)
            except AudioDeviceError:
                await self._give_up(item.speech_id)

    def _put(self, item: _Audio | _End) -> None:
        if item.speech_id in self._stopped:
            return
        self._queue.append(item)
        self._has_items.set()

    async def _take(self) -> _Audio | _End:
        while not self._queue:
            self._has_items.clear()
            await self._has_items.wait()
        return self._queue.popleft()

    async def _stop_where(self, is_target: Callable[[str], bool]) -> list[str]:
        # 1) 멈출 말하기를 고릅니다. 내고 있던 것을 앞에 둡니다.
        targets: list[str] = []
        is_current_stopped = self._current_id is not None and is_target(self._current_id)
        if self._current_id is not None and is_current_stopped:
            targets.append(self._current_id)
        for item in self._queue:
            if is_target(item.speech_id) and item.speech_id not in targets:
                targets.append(item.speech_id)
        if not targets:
            return []

        # 2) 기다리던 소리를 버리고, 뒤늦게 오는 조각도 버리도록 기억합니다.
        self._queue = deque(item for item in self._queue if item.speech_id not in targets)
        self._stopped.extend(targets)

        # 3) 내고 있던 것이면 스피커를 바로 조용히 합니다.
        if is_current_stopped:
            self._hold(None)
            self._current_segment = None
            await self._speaker.stop()
        return targets

    async def _play(self, item: _Audio) -> None:
        # 1) 말하기와 문장의 시작을 알립니다.
        if item.speech_id != self._current_id:
            self._hold(item.speech_id)
            self._current_segment = None
            await self._listener.playback_began(item.speech_id)
        if item.segment != self._current_segment and self._is_live(item.speech_id):
            self._current_segment = item.segment
            await self._listener.segment_started(item.speech_id, item.segment)

        # 2) 측정값 간격만큼씩 잘라 내면서 크기를 잽니다.
        piece_bytes = max(1, round(item.sample_rate * LEVEL_INTERVAL_SECONDS)) * PCM_SAMPLE_BYTES
        for start in range(0, len(item.audio), piece_bytes):
            if not self._is_live(item.speech_id):
                return
            piece = item.audio[start : start + piece_bytes]
            await self._speaker.play(piece, item.sample_rate)
            # 끝에 남은 짧은 자투리는 재지 않습니다.
            if len(piece) * 2 >= piece_bytes and self._is_live(item.speech_id):
                await self._listener.speaker_levels(measure_levels(piece, item.sample_rate))

    async def _finish(self, item: _End) -> None:
        # 1) 건넨 소리가 다 날 때까지 기다립니다. 그 사이에 멈췄으면 알리지 않습니다.
        had_audio = self._current_id == item.speech_id
        if had_audio:
            await self._speaker.flush()
            if not self._is_live(item.speech_id):
                return

        # 2) 음성을 만들지 못해 그친 말하기면 말 대신 안내음을 냅니다. 그 사이에 멈췄으면 알리지 않습니다.
        if item.has_failed and not await self._play_failure_tone(item.speech_id):
            return

        # 3) 끝났음을 알립니다.
        self._hold(None)
        self._current_segment = None
        is_completed = had_audio and not item.has_failed
        await self._listener.playback_finished(item.speech_id, is_completed=is_completed)

    async def _play_failure_tone(self, speech_id: str) -> bool:
        """
        음성을 만들지 못했다는 안내음을 끝까지 냅니다(VR-18).

        @param speech_id: 그친 말하기의 식별 값
        @returns: 끝까지 냈거나 낼 안내음이 없으면 True. 내는 사이에 멈췄으면 False
        """
        tone = self._failure_tone
        if tone is None:
            return True
        # 안내음을 내는 동안에도 멈추라는 말을 들을 수 있게, 이 말하기를 내고 있는 것으로 둡니다.
        self._hold(speech_id)
        await self._speaker.play(tone.audio, tone.sample_rate)
        if not self._is_live(speech_id):
            return False
        await self._speaker.flush()
        return self._is_live(speech_id)

    async def _give_up(self, speech_id: str) -> None:
        """
        스피커를 쓸 수 없어 말하기 하나를 그만둡니다. 남은 소리를 버리고, 끝까지 들려주지 못했다고 알립니다.

        답은 화면에 남아 있습니다. 끝났다고 알려야 백엔드가 그 말이 끝나기를 기다리던 일을 이어 갑니다.
        """
        logger.warning("스피커를 쓸 수 없어 음성을 내지 못했습니다.")
        self._queue = deque(item for item in self._queue if item.speech_id != speech_id)
        self._stopped.append(speech_id)
        if self._current_id == speech_id:
            self._hold(None)
            self._current_segment = None
        await self._listener.playback_finished(speech_id, is_completed=False)

    def _hold(self, speech_id: str | None) -> None:
        """
        내고 있는 말하기를 바꿉니다. 조용하다가 소리를 내기 시작했거나 소리가 그쳤으면 알립니다.

        @param speech_id: 이제 내는 말하기의 식별 값. 내는 것이 없으면 None
        """
        was_speaking = self._current_id is not None
        is_speaking = speech_id is not None
        self._current_id = speech_id
        if self._watcher is None or was_speaking == is_speaking:
            return
        if is_speaking:
            self._watcher.speech_started()
        else:
            self._watcher.speech_ended()

    def _is_live(self, speech_id: str) -> bool:
        """내고 있는 말하기가 그대로인지(도중에 멈추지 않았는지)."""
        return self._current_id == speech_id
