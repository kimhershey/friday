"""
@file power_off_service.py
@description 전원 동작을 호스트 에이전트에 시키는 서비스 — PC를 깨워야 하는 예약이 있으면 종료를 최대 절전으로 바꿉니다(PW-02, 설계 결정 D4).
@module backend.app.services.power_off_service

완전히 꺼진 PC는 깨우기 타이머로 켤 수 없습니다. 그래서 프라이데이에게 시킨 종료는,
"PC를 깨워서" 하기로 한 예약이 남아 있으면 최대 절전으로 내립니다. 최대 절전을 쓸 수 없는 PC면
절전으로, 그것도 안 되면 완전히 끄고 그 예약이 PC를 깨우지 못함을 알립니다.
전원 도구(바로 하는 종료)와 전원 예약(미뤄 둔 종료)이 함께 씁니다.
예약한 일을 마친 뒤 PC를 다시 내리는 일(PW-04)도 여기서 합니다.
"""

import logging
from dataclasses import dataclass

from sqlalchemy.exc import SQLAlchemyError

from backend.app.services.host_control_service import HostCommandFailedError, HostControlService
from backend.app.services.schedule_service import ScheduleService, WakingSchedule
from shared.domain.schedule_phrases import say_moment
from shared.protocol.host_control import (
    COMMAND_INPUT_IDLE,
    COMMAND_POWER_RUN,
    ControlErrorCode,
    InputIdleData,
    NoArguments,
    PowerAction,
    PowerArguments,
    PowerData,
)

logger = logging.getLogger(__name__)

# 종료 대신 해 보는 동작. 앞의 것을 쓸 수 없는 PC면 다음 것을 해 봅니다.
_INSTEAD_OF_SHUTDOWN = (PowerAction.HIBERNATE, PowerAction.SLEEP)

_REPLACED = (
    "{when}에 PC를 깨워야 하는 '{title}' 예약이 있어, 완전히 끄지 않고 최대 절전으로 내립니다."
)
_REPLACED_BY_SLEEP = (
    "{when}에 PC를 깨워야 하는 '{title}' 예약이 있는데 이 PC는 최대 절전을 쓸 수 없어, "
    "완전히 끄지 않고 절전으로 내립니다."
)
_NOT_REPLACED = (
    "이 PC는 최대 절전과 절전을 쓸 수 없어 완전히 끕니다. "
    "{when}의 '{title}' 예약은 PC를 직접 켜야 수행됩니다."
)
_KEEPS_APPS = "열려 있는 프로그램은 그대로 남습니다."


@dataclass(frozen=True)
class PowerPlan:
    """
    전원 동작 하나를 어떻게 할지.

    @param requested: 시킨 동작
    @param waking: 종료를 시켰는데 PC를 깨워야 하는 예약이 남아 있으면 그 예약. 없으면 None
    """

    requested: PowerAction
    waking: WakingSchedule | None

    @property
    def is_replaced(self) -> bool:
        """종료를 다른 동작으로 바꿔서 하는지."""
        return self.waking is not None

    @property
    def reason(self) -> str | None:
        """바꿔서 하는 까닭(하기 전에 말이나 화면으로 알리는 글). 바꾸지 않으면 None."""
        if self.waking is None:
            return None
        return _say(_REPLACED, self.waking)

    @property
    def impact(self) -> str | None:
        """승인 내용에 적는 글: 바꿔서 하는 까닭과, 프로그램이 닫히지 않음. 바꾸지 않으면 None."""
        reason = self.reason
        return None if reason is None else f"{reason} {_KEEPS_APPS}"


@dataclass(frozen=True)
class PowerOutcome:
    """
    호스트 에이전트가 받아들인 전원 동작.

    @param data: 받아들인 동작과, 몇 초 뒤에 하는지
    @param note: 시킨 것과 다르게 한 까닭, 또는 바꾸지 못해 생기는 일. 시킨 대로 했으면 None
    """

    data: PowerData
    note: str | None


def _say(template: str, waking: WakingSchedule) -> str:
    """깨울 예약의 때와 이름을 넣어 문장을 만듭니다."""
    return template.format(when=say_moment(waking.at), title=waking.title)


def _note_for(action: PowerAction, waking: WakingSchedule) -> str:
    """종료 대신 한 동작에 맞는 까닭의 글."""
    template = _REPLACED if action is PowerAction.HIBERNATE else _REPLACED_BY_SLEEP
    return _say(template, waking)


class PowerOffService:
    """
    전원 동작을 호스트 에이전트에 시키는 서비스.

    @param host: 호스트 에이전트에 명령을 보내는 서비스
    @param schedules: 예약 서비스. PC를 깨워야 하는 예약을 알아봅니다.
    """

    def __init__(self, *, host: HostControlService, schedules: ScheduleService) -> None:
        self._host = host
        self._schedules = schedules

    async def plan(self, action: PowerAction) -> PowerPlan:
        """
        전원 동작을 어떻게 할지 정합니다. 아직 아무것도 하지 않습니다.

        @param action: 시킨 동작
        @returns: 종료이고 PC를 깨워야 하는 예약이 있으면 그 예약을 담은 계획
        """
        if action is not PowerAction.SHUTDOWN:
            return PowerPlan(requested=action, waking=None)
        try:
            waking = await self._schedules.next_waking()
        except (SQLAlchemyError, OSError):
            # 예약을 읽지 못해도 사용자가 시킨 종료는 합니다.
            logger.warning("깨울 예약을 읽지 못해 종료를 바꾸지 않습니다", exc_info=True)
            waking = None
        return PowerPlan(requested=action, waking=waking)

    async def _send(self, action: PowerAction, timeout_seconds: float) -> PowerData:
        """호스트 에이전트에 동작 하나를 시킵니다."""
        return await self._host.run(
            COMMAND_POWER_RUN,
            PowerArguments(action=action),
            PowerData,
            timeout_seconds=timeout_seconds,
        )

    async def run(self, plan: PowerPlan, *, timeout_seconds: float) -> PowerOutcome:
        """
        계획대로 전원 동작을 시킵니다.

        @param plan: `plan`이 정한 계획
        @param timeout_seconds: 호스트 에이전트의 답을 기다리는 시간(동작 하나마다)
        @raises HostControlError: 호스트 에이전트가 받아들이지 않았을 때
        """
        waking = plan.waking
        if waking is None:
            return PowerOutcome(data=await self._send(plan.requested, timeout_seconds), note=None)

        # 종료 대신: 최대 절전, 안 되면 절전. 이 PC에서 쓸 수 없다는 답일 때만 다음 것을 해 봅니다.
        for action in _INSTEAD_OF_SHUTDOWN:
            try:
                data = await self._send(action, timeout_seconds)
            except HostCommandFailedError as error:
                if error.code is not ControlErrorCode.UNSUPPORTED:
                    raise
                continue
            return PowerOutcome(data=data, note=_note_for(action, waking))

        # 둘 다 쓸 수 없는 PC: 시킨 대로 끄고, 예약이 PC를 깨우지 못함을 알립니다.
        data = await self._send(plan.requested, timeout_seconds)
        return PowerOutcome(data=data, note=_say(_NOT_REPLACED, waking))

    async def user_idle_seconds(self, *, timeout_seconds: float) -> float:
        """
        사용자가 키보드와 마우스를 마지막으로 쓴 뒤로 흐른 시간을 호스트 에이전트에 묻습니다.

        @param timeout_seconds: 답을 기다리는 시간
        @returns: 흐른 시간(초)
        @raises HostControlError: 호스트 에이전트가 없거나 재지 못했을 때
        """
        idle = await self._host.run(
            COMMAND_INPUT_IDLE, NoArguments(), InputIdleData, timeout_seconds=timeout_seconds
        )
        return idle.idle_seconds

    async def put_back_to_sleep(self, *, timeout_seconds: float) -> PowerData:
        """
        예약한 일을 하려고 깨어난 PC를 다시 내립니다. 최대 절전으로, 쓸 수 없는 PC면 절전으로 내립니다.

        완전히 끄지는 않습니다. 꺼진 PC는 다음 예약이 깨우지 못하기 때문입니다.

        @param timeout_seconds: 호스트 에이전트의 답을 기다리는 시간(동작 하나마다)
        @returns: 받아들인 동작과, 몇 초 뒤에 하는지
        @raises HostControlError: 호스트 에이전트가 받아들이지 않았을 때
        """
        try:
            return await self._send(PowerAction.HIBERNATE, timeout_seconds)
        except HostCommandFailedError as error:
            if error.code is not ControlErrorCode.UNSUPPORTED:
                raise
        return await self._send(PowerAction.SLEEP, timeout_seconds)
