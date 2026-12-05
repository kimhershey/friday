"""
@file startup_control.py
@description PC 제어와 조회(HST-CTL) — 자동 시작(로그온 작업), 깨우기 타이머, Windows 자동 로그인의 상태를 알리고 앞의 둘을 바꿉니다(PW-03, PW-05).
@module agent.control.startup_control

첫 설정 화면의 "자동 시작" 단계(UI-18)가 씁니다. 작업 스케줄러와 전원 설정을 다루는 어댑터는
설치 단계와 같은 것(`shared.system`)을 쓰므로, 설치가 등록한 작업과 여기서 보는 작업이 같습니다.
Windows의 자동 로그인은 바꾸지 않고 읽기만 합니다.
"""

import logging
import os
from pathlib import Path
from typing import Protocol

from agent.control.ports import ControlError
from agent.control.windows_auto_login import AutoLoginReader, build_auto_login_reader
from shared.protocol.host_control import ControlErrorCode, NoArguments
from shared.protocol.host_startup import StartupSetArguments, StartupStatusData, SwitchState
from shared.system.commands import SubprocessRunner
from shared.system.power_config import WakeTimerSetting, WindowsPowerConfig
from shared.system.task_scheduler import (
    LogonTask,
    WindowsTaskScheduler,
    build_friday_logon_task,
    points_to,
)

logger = logging.getLogger(__name__)

_AUTOSTART_FAILED = "로그온 작업을 바꾸지 못했습니다. 관리자 권한이 필요할 수 있습니다."
_WAKE_TIMERS_FAILED = "전원 설정을 바꾸지 못했습니다. 관리자 권한이 필요할 수 있습니다."


class TaskScheduler(Protocol):
    """작업 스케줄러에 시키는 일의 약속."""

    async def read_action(self, name: str) -> tuple[str, str, str] | None: ...

    async def register(self, task: LogonTask) -> str | None: ...

    async def delete(self, name: str) -> str | None: ...


class PowerConfig(Protocol):
    """전원 설정에 시키는 일의 약속."""

    async def read_wake_timers(self) -> WakeTimerSetting | None: ...

    async def enable_wake_timers(self) -> str | None: ...

    async def disable_wake_timers(self) -> str | None: ...


def _switch(value: bool | None) -> SwitchState:
    if value is None:
        return SwitchState.UNKNOWN
    return SwitchState.ON if value else SwitchState.OFF


class StartupControl:
    """자동 시작과 깨우기 타이머를 보고 바꾸는 처리기."""

    def __init__(
        self,
        *,
        scheduler: TaskScheduler,
        power: PowerConfig,
        auto_login: AutoLoginReader,
        task: LogonTask,
    ) -> None:
        """
        @param scheduler: 작업 스케줄러 어댑터
        @param power: 전원 설정 어댑터
        @param auto_login: 자동 로그인을 읽는 구현
        @param task: 이 설치의 프라이데이를 띄우는 로그온 작업
        """
        self._scheduler = scheduler
        self._power = power
        self._auto_login = auto_login
        self._task = task

    async def status(self, _arguments: NoArguments) -> StartupStatusData:
        """지금 상태를 알립니다."""
        return await self._read()

    async def change(self, arguments: StartupSetArguments) -> StartupStatusData:
        """
        적은 설정을 바꾸고, 바꾼 뒤의 상태를 알립니다.

        @raises ControlError: Windows가 바꾸기를 받아들이지 않았을 때
        """
        # 1) 로그온 작업을 등록하거나 지웁니다.
        if arguments.autostart is not None:
            if arguments.autostart:
                failure = await self._scheduler.register(self._task)
            else:
                failure = await self._scheduler.delete(self._task.name)
            if failure is not None:
                logger.warning("로그온 작업을 바꾸지 못했습니다")
                raise ControlError(ControlErrorCode.FAILED, _AUTOSTART_FAILED)

        # 2) 깨우기 타이머를 바꿉니다.
        if arguments.wake_timers is not None:
            if arguments.wake_timers:
                failure = await self._power.enable_wake_timers()
            else:
                failure = await self._power.disable_wake_timers()
            if failure is not None:
                logger.warning("깨우기 타이머 설정을 바꾸지 못했습니다")
                raise ControlError(ControlErrorCode.FAILED, _WAKE_TIMERS_FAILED)
        return await self._read()

    async def _read(self) -> StartupStatusData:
        # 로그온 작업: 등록돼 있고 이 설치를 가리킬 때만 켜진 것으로 봅니다.
        action = await self._scheduler.read_action(self._task.name)
        is_registered = action is not None and points_to(action, self._task)

        setting = await self._power.read_wake_timers()
        wake_timers = None if setting is None else setting.is_enabled
        return StartupStatusData(
            autostart=_switch(is_registered),
            wake_timers=_switch(wake_timers),
            auto_login=_switch(self._auto_login.read()),
        )


def build_startup_control() -> StartupControl | None:
    """
    이 운영체제의 자동 시작 처리기를 만듭니다. 작업 실행기가 호스트 에이전트를 저장소 루트에서 띄우므로,
    지금 일하는 폴더와 지금의 Python이 로그온 작업이 가리킬 자리입니다.

    @returns: 처리기. Windows가 아니면 None
    """
    auto_login = build_auto_login_reader()
    if auto_login is None:
        return None
    runner = SubprocessRunner()
    return StartupControl(
        scheduler=WindowsTaskScheduler(runner),
        power=WindowsPowerConfig(runner),
        auto_login=auto_login,
        task=build_friday_logon_task(Path.cwd(), dict(os.environ)),
    )
