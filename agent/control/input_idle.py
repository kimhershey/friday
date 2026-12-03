"""
@file input_idle.py
@description PC 제어와 조회(HST-CTL-05) — 사용자가 PC를 쓰지 않은 시간을 알려 달라는 명령을 처리합니다(PW-04).
@module agent.control.input_idle

예약한 일을 마친 뒤 PC를 다시 끄기 전에, 백엔드가 사용자가 PC를 쓰고 있는지 알아보는 데 씁니다.
"""

import asyncio

from agent.control.ports import ControlError, IdleProbe
from shared.protocol.host_control import ControlErrorCode, InputIdleData, NoArguments

_FAILED = "입력이 없던 시간을 재지 못했습니다. {reason}"


class InputIdle:
    """입력이 없던 시간을 재서 알려 줍니다."""

    def __init__(self, probe: IdleProbe) -> None:
        """
        @param probe: 운영체제에 마지막 입력의 때를 묻는 구현
        """
        self._probe = probe

    async def read(self, arguments: NoArguments) -> InputIdleData:
        """
        사용자가 키보드와 마우스를 마지막으로 쓴 뒤로 흐른 시간을 알려 줍니다.

        @raises ControlError: 재지 못했을 때
        """
        try:
            seconds = await asyncio.to_thread(self._probe.idle_seconds)
        except OSError as error:
            reason = error.strerror or type(error).__name__
            raise ControlError(ControlErrorCode.FAILED, _FAILED.format(reason=reason)) from error
        return InputIdleData(idle_seconds=max(seconds, 0.0))
