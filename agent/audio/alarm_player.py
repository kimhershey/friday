"""
@file alarm_player.py
@description 소리(HST-AUD) — 알람음을 울립니다. 울려야 하는 알람이 있는 동안 점점 크게 되풀이합니다(SC-02).
@module agent.audio.alarm_player

무엇을 언제 울릴지는 작업 실행기가 정해 목록으로 알려 줍니다(IF-08). 여기서는 목록이 비어 있지 않은 동안
알람음을 내고, 비면 바로 그칩니다. 사용자가 말하는 동안에는 소리를 내지 않아 대답이 잘 들리게 합니다.
작업 실행기와의 연결이 끊긴 채로 너무 오래 울리지 않도록, 울리기 시작한 지 한도를 넘은 알람은 스스로 그칩니다.
"""

import asyncio
import logging
from collections.abc import Callable, Sequence
from datetime import UTC, datetime

from agent.audio.alarm_tone import ALARM_SAMPLE_RATE, alarm_volume, build_alarm_cycle, scale_pcm
from agent.audio.ports import AudioDeviceError, Speaker
from shared.config.settings import AlarmSettings
from shared.protocol.alarm_link import RingingAlarm

logger = logging.getLogger(__name__)

_BYTES_PER_SAMPLE = 2
# 조용히 있는 동안(사용자가 말하는 중) 다시 살피는 간격(초).
_QUIET_POLL_SECONDS = 0.1
# 소리 장치를 쓰지 못했을 때 다시 해 보기까지의 시간(초).
_DEVICE_RETRY_SECONDS = 2.0


class AlarmPlayer:
    """
    알람음 재생기.

    @param speaker: 스피커
    @param settings: 처음의 소리 크기, 커지는 시간, 스스로 그치는 한도
    @param is_quiet: 지금 소리를 내면 안 되는지(사용자가 말하는 중). 비우면 늘 냅니다.
    @param cycle_seconds: 한 바퀴에 들이는 가장 짧은 시간. 비우면 알람음 한 바퀴의 길이입니다.
        스피커가 소리를 받아만 두고 바로 돌아와도 이 간격보다 빨리 되풀이하지 않습니다.
    @param now: 지금 시각(UTC)을 주는 함수. 테스트에서 바꿉니다.
    """

    def __init__(
        self,
        *,
        speaker: Speaker,
        settings: AlarmSettings,
        is_quiet: Callable[[], bool] = lambda: False,
        cycle_seconds: float | None = None,
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._speaker = speaker
        self._settings = settings
        self._is_quiet = is_quiet
        self._now = now
        self._cycle = build_alarm_cycle()
        natural_seconds = len(self._cycle) / (_BYTES_PER_SAMPLE * ALARM_SAMPLE_RATE)
        self._cycle_seconds = cycle_seconds if cycle_seconds is not None else natural_seconds
        self._alarms: tuple[RingingAlarm, ...] = ()
        self._changed = asyncio.Event()

    @property
    def is_ringing(self) -> bool:
        """지금 울려야 하는 알람이 있는지."""
        return self._elapsed_seconds() is not None

    def set_alarms(self, alarms: Sequence[RingingAlarm]) -> None:
        """
        울려야 하는 알람의 전체 목록을 바꿉니다. 비우면 곧 그칩니다.

        @param alarms: 울리고 있는 알람
        """
        self._alarms = tuple(alarms)
        self._changed.set()

    def _elapsed_seconds(self) -> float | None:
        """
        가장 늦게 울리기 시작한 알람이 울린 시간. 울릴 알람이 없으면 None입니다.

        한도를 넘은 알람은 세지 않습니다. 새 알람이 울리면 소리를 처음 크기부터 다시 키웁니다.
        """
        now = self._now()
        elapsed = [(now - alarm.ringing_since).total_seconds() for alarm in self._alarms]
        live = [seconds for seconds in elapsed if seconds <= self._settings.max_ring_seconds]
        return min(live) if live else None

    async def _ring_once(self, elapsed_seconds: float) -> None:
        """알람음 한 바퀴를 지금의 크기로 냅니다."""
        volume = alarm_volume(
            elapsed_seconds,
            start_volume=self._settings.start_volume,
            ramp_seconds=self._settings.ramp_seconds,
        )
        await self._speaker.play(scale_pcm(self._cycle, volume), ALARM_SAMPLE_RATE)
        await self._speaker.flush()

    async def _wait(self, stop_event: asyncio.Event, seconds: float | None) -> None:
        """목록이 바뀌거나, 멈추라는 신호가 오거나, 시간이 지날 때까지 기다립니다."""
        waits = [asyncio.create_task(self._changed.wait()), asyncio.create_task(stop_event.wait())]
        try:
            await asyncio.wait(waits, timeout=seconds, return_when=asyncio.FIRST_COMPLETED)
        finally:
            for task in waits:
                task.cancel()

    async def run(self, stop_event: asyncio.Event) -> None:
        """
        멈추라는 신호가 올 때까지, 울려야 하는 알람이 있는 동안 알람음을 냅니다.

        @param stop_event: 켜지면 그치고 돌아옵니다.
        """
        loop = asyncio.get_running_loop()
        was_ringing = False
        while not stop_event.is_set():
            # 목록을 읽기 전에 "바뀜" 표시를 지웁니다. 읽은 뒤에 바뀌면 아래의 기다림이 바로 깹니다.
            self._changed.clear()
            elapsed = self._elapsed_seconds()
            # 울릴 것이 없으면: 울리던 소리를 바로 끊고, 목록이 바뀔 때까지 기다립니다.
            if elapsed is None:
                if was_ringing:
                    await self._speaker.stop()
                    was_ringing = False
                await self._wait(stop_event, None)
                continue
            # 사용자가 말하는 중이면: 소리를 내지 않고 잠깐 기다립니다.
            if self._is_quiet():
                await self._wait(stop_event, _QUIET_POLL_SECONDS)
                continue
            # 한 바퀴를 냅니다. 장치를 못 쓰면 잠시 뒤에 다시 해 봅니다.
            began = loop.time()
            try:
                await self._ring_once(elapsed)
                was_ringing = True
            except AudioDeviceError:
                logger.warning("소리 장치를 쓸 수 없어 알람음을 내지 못했습니다")
                await self._wait(stop_event, _DEVICE_RETRY_SECONDS)
                continue
            # 스피커가 일찍 돌아왔으면 한 바퀴의 남은 시간을 기다립니다. 목록이 바뀌면 바로 깹니다.
            left_seconds = self._cycle_seconds - (loop.time() - began)
            if left_seconds > 0:
                await self._wait(stop_event, left_seconds)
        if was_ringing:
            await self._speaker.stop()
