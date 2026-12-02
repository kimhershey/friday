"""
@file power_control.py
@description PC 제어와 조회(HST-CTL-05) — 화면 잠금, 절전, 최대 절전, 종료, 재시작을 합니다(PW-01).
@module agent.control.power_control

- 화면 잠금은 바로 합니다.
- 그 밖의 동작은 받아들였다고 먼저 답하고, 정해 둔 틈이 지난 뒤에 합니다. PC가 꺼지거나 잠들면
  답을 보낼 수 없고, 프라이데이가 하던 말도 끊기기 때문입니다.
- 이 PC에서 할 수 없는 동작(최대 절전이 꺼져 있음 등)은 한 척하지 않고 못 한다고 알립니다.
- 프로그램을 강제로 닫지 않습니다(PW-06).
"""

import asyncio
import logging
from collections.abc import Awaitable, Callable
from functools import partial

from agent.control.ports import ControlError, PowerController
from shared.protocol.host_control import ControlErrorCode, PowerAction, PowerArguments, PowerData

logger = logging.getLogger(__name__)

_FAILED = "전원 동작을 하지 못했습니다: {reason}"
_BUSY = "이미 받아들인 전원 동작({pending})을 하려는 중입니다. 그 동작이 곧 수행됩니다."
_UNSUPPORTED = {
    PowerAction.SLEEP: "이 PC는 절전을 쓸 수 없습니다.",
    PowerAction.HIBERNATE: (
        "이 PC는 최대 절전을 쓸 수 없습니다. Windows의 전원 설정에서 최대 절전이 꺼져 있을 수 있습니다."
    ),
}
_UNSUPPORTED_DEFAULT = "이 PC에서는 할 수 없는 전원 동작입니다."


class PowerControl:
    """전원 명령을 받아 운영체제에 시킵니다."""

    def __init__(
        self,
        controller: PowerController,
        *,
        grace_seconds: float,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        """
        @param controller: 전원 동작을 운영체제에 시키는 구현
        @param grace_seconds: 받아들인 뒤 실제로 하기까지 두는 틈(초). 화면 잠금에는 쓰지 않습니다.
        @param sleep: 기다리는 함수. 테스트에서 바꿉니다.
        """
        self._controller = controller
        self._grace_seconds = grace_seconds
        self._sleep = sleep
        self._pending: asyncio.Task[None] | None = None
        self._pending_action: PowerAction | None = None

    async def _perform(self, action: PowerAction) -> None:
        """운영체제에 동작을 시킵니다. 절전은 PC가 깨어날 때까지 돌아오지 않을 수 있습니다."""
        await asyncio.to_thread(partial(self._controller.perform, action))

    async def _perform_later(self, action: PowerAction) -> None:
        """틈을 둔 뒤에 동작을 합니다. 이때의 실패는 알릴 곳이 없어 로그에 남깁니다."""
        try:
            await self._sleep(self._grace_seconds)
            await self._perform(action)
        except OSError as error:
            reason = error.strerror or type(error).__name__
            logger.error("받아들인 전원 동작(%s)을 하지 못했습니다: %s", action.value, reason)
        finally:
            self._pending_action = None

    async def run(self, arguments: PowerArguments) -> PowerData:
        """
        전원 동작을 받아들입니다.

        @returns: 받아들인 동작과, 몇 초 뒤에 하는지(화면 잠금은 0)
        @raises ControlError: 이 PC에서 할 수 없거나, 앞서 받아들인 동작을 하려는 중이거나, 잠그지 못했을 때
        """
        action = arguments.action
        # 1. 할 수 없는 동작은 받아들이지 않습니다.
        is_supported = await asyncio.to_thread(partial(self._controller.supports, action))
        if not is_supported:
            detail = _UNSUPPORTED.get(action, _UNSUPPORTED_DEFAULT)
            raise ControlError(ControlErrorCode.UNSUPPORTED, detail)

        # 2. 앞서 받아들인 동작이 남아 있으면 겹쳐 받지 않습니다.
        if self._pending_action is not None:
            detail = _BUSY.format(pending=self._pending_action.value)
            raise ControlError(ControlErrorCode.FAILED, detail)

        # 3. 화면 잠금은 바로 하고 결과를 그대로 알립니다.
        if action is PowerAction.LOCK:
            try:
                await self._perform(action)
            except OSError as error:
                reason = error.strerror or type(error).__name__
                raise ControlError(
                    ControlErrorCode.FAILED, _FAILED.format(reason=reason)
                ) from error
            return PowerData(action=action, delay_seconds=0)

        # 4. 그 밖의 동작은 먼저 답하고, 틈을 둔 뒤에 합니다.
        self._pending_action = action
        self._pending = asyncio.create_task(self._perform_later(action))
        return PowerData(action=action, delay_seconds=self._grace_seconds)

    async def settle(self) -> None:
        """받아들인 동작이 끝날 때까지 기다립니다(테스트와 종료 정리에서 씀)."""
        if self._pending is not None:
            await self._pending
