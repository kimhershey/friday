"""
@file yield_watch.py
@description GPU 관리자(SCH-GPU) — 양보할 프로그램이 켜져 있는 동안 운영 모드를 바꾸고, 끝나면 일반 모드로 돌아옵니다(NF-03).
@module scheduler.gpu.yield_watch

운영 모드를 고치는 곳은 여기 하나입니다. 양보할 프로그램과 양보하는 방식은 백엔드가 설정 창에서 받아
settings 테이블에 적고, 여기서는 정해진 간격으로 켜져 있는 프로그램과 견주어 운영 모드를 적습니다.
추론 서버 관리자와 음성 서버 관리자는 그 값을 읽어 모델과 서버를 올리고 내립니다.
"""

import asyncio
import contextlib
import logging
import time
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass

from scheduler.gpu.ports import RunningProgramProbe
from shared.db.engine import SessionFactory, session_scope
from shared.db.repositories.settings_repository import SettingsRepository
from shared.domain.operating_mode import (
    OPERATING_MODE_SETTING_KEY,
    OperatingMode,
    parse_operating_mode,
)
from shared.domain.yield_policy import (
    YIELD_POLICY_SETTING_KEY,
    YIELDING_TO_SETTING_KEY,
    YieldPolicy,
    find_yield_program,
    parse_yield_policy,
)

logger = logging.getLogger(__name__)

# 운영 모드가 바뀌었을 때 부르는 함수(서버를 바로 맞추게 합니다).
ModeChangeListener = Callable[[], Awaitable[None]]


@dataclass(frozen=True)
class _Stored:
    """settings 테이블에 적혀 있는 것."""

    policy: YieldPolicy
    mode: OperatingMode
    yielding_to: str | None


class YieldWatcher:
    """
    양보할 프로그램을 살펴 운영 모드를 바꾸는 감시기.

    양보는 프로그램이 보이는 대로 바로 하고, 돌아오는 것은 프로그램이 끝난 뒤 정해진 시간을 기다립니다.
    게임이 다시 뜨거나 실행기가 게임을 띄우는 사이에 모델을 올렸다 내렸다 하지 않기 위해서입니다.

    @param probe: 켜져 있는 프로그램을 알아내는 도구
    @param session_factory: DB 세션을 만드는 공장
    @param interval_seconds: 살피는 간격. 0이면 살피지 않고 운영 모드도 건드리지 않습니다.
    @param return_seconds: 프로그램이 끝난 뒤 일반 모드로 돌아오기까지 기다리는 시간
    @param listeners: 운영 모드가 바뀌면 부를 함수들
    @param clock: 흐른 시간을 재는 시계(테스트에서 바꿉니다)
    """

    def __init__(
        self,
        *,
        probe: RunningProgramProbe,
        session_factory: SessionFactory,
        interval_seconds: float,
        return_seconds: float,
        listeners: Sequence[ModeChangeListener] = (),
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._probe = probe
        self._session_factory = session_factory
        self._interval_seconds = interval_seconds
        self._return_seconds = return_seconds
        self._listeners = tuple(listeners)
        self._clock = clock
        # 양보할 프로그램이 처음 보이지 않은 때. 보이는 동안에는 None입니다.
        self._clear_since: float | None = None
        self._has_checked = False

    @property
    def is_enabled(self) -> bool:
        """살피도록 설정됐는지."""
        return self._interval_seconds > 0

    async def run(self, stop_event: asyncio.Event) -> None:
        """
        멈추라는 신호가 올 때까지 간격마다 살핍니다.

        @param stop_event: 켜지면 멈춥니다.
        """
        if not self.is_enabled:
            logger.info("양보할 프로그램 살피기를 껐습니다(간격 0)")
            return
        while not stop_event.is_set():
            try:
                await self.check_once()
            except Exception:
                logger.exception("양보할 프로그램을 살피다 오류가 났습니다")
            with contextlib.suppress(TimeoutError):
                async with asyncio.timeout(self._interval_seconds):
                    await stop_event.wait()

    async def check_once(self) -> OperatingMode | None:
        """
        한 번 살펴 운영 모드를 맞춥니다.

        @returns 살핀 뒤의 운영 모드. 켜져 있는 프로그램을 알아내지 못했으면 None(모드를 그대로 둡니다)
        """
        # 1) 규칙과 지금 적혀 있는 모드를 읽고, 켜져 있는 프로그램을 알아냅니다.
        stored = await self._read()
        running_names = await self._probe.list_names()
        if running_names is None:
            return None

        # 2) 지금 있어야 할 모드를 정합니다.
        program = find_yield_program(stored.policy, running_names)
        mode = self._decide(stored, program)
        self._has_checked = True

        # 3) 달라졌을 때만 적고 알립니다.
        yielding_to = self._yielding_to(stored, mode, program)
        if mode is stored.mode and yielding_to == stored.yielding_to:
            return mode
        await self._write(mode, yielding_to)
        if mode is not stored.mode:
            logger.info(
                "운영 모드를 바꿨습니다: %s → %s (양보할 프로그램이 %s)",
                stored.mode.value,
                mode.value,
                "켜져 있음" if program is not None else "없음",
            )
            await self._notify()
        return mode

    def _decide(self, stored: _Stored, program: str | None) -> OperatingMode:
        """켜져 있는 양보할 프로그램과 지금의 모드로, 있어야 할 모드를 정합니다."""
        # 양보할 프로그램이 켜져 있으면 바로 양보합니다.
        if program is not None:
            self._clear_since = None
            return stored.policy.yield_mode
        if stored.mode is OperatingMode.NORMAL:
            self._clear_since = None
            return OperatingMode.NORMAL

        # 작업 실행기가 막 떴을 때 남아 있던 양보는 기다리지 않고 풉니다.
        if not self._has_checked:
            return OperatingMode.NORMAL

        # 프로그램이 끝난 뒤 정해진 시간 동안은 양보한 채로 둡니다.
        now = self._clock()
        if self._clear_since is None:
            self._clear_since = now
        if now - self._clear_since < self._return_seconds:
            return stored.mode
        self._clear_since = None
        return OperatingMode.NORMAL

    @staticmethod
    def _yielding_to(stored: _Stored, mode: OperatingMode, program: str | None) -> str | None:
        """어느 프로그램에 양보하고 있는지 정합니다. 끝난 뒤 기다리는 동안에는 앞서 적은 이름을 둡니다."""
        if mode is OperatingMode.NORMAL:
            return None
        if program is not None:
            return program
        return stored.yielding_to

    async def _read(self) -> _Stored:
        async with session_scope(self._session_factory) as session:
            settings = SettingsRepository(session)
            policy = parse_yield_policy(await settings.get(YIELD_POLICY_SETTING_KEY))
            mode = parse_operating_mode(await settings.get(OPERATING_MODE_SETTING_KEY))
            yielding_to = await settings.get(YIELDING_TO_SETTING_KEY)
        return _Stored(
            policy=policy,
            mode=mode,
            yielding_to=yielding_to if isinstance(yielding_to, str) else None,
        )

    async def _write(self, mode: OperatingMode, yielding_to: str | None) -> None:
        async with session_scope(self._session_factory) as session:
            settings = SettingsRepository(session)
            await settings.set(OPERATING_MODE_SETTING_KEY, mode.value)
            if yielding_to is None:
                await settings.delete(YIELDING_TO_SETTING_KEY)
            else:
                await settings.set(YIELDING_TO_SETTING_KEY, yielding_to)

    async def _notify(self) -> None:
        """서버를 맞추는 쪽에 알립니다. 한쪽이 실패해도 다른 쪽에는 알립니다."""
        for listener in self._listeners:
            try:
                await listener()
            except Exception:
                logger.exception("운영 모드가 바뀐 것을 알리다 오류가 났습니다")
