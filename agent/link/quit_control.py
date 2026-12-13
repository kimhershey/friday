"""
@file quit_control.py
@description 작업 실행기 연결(HST-LINK) — 백엔드가 시킨 대로 프라이데이를 끝냅니다(말로 한 "프라이데이 종료").
@module agent.link.quit_control

트레이의 "종료"와 같은 길로 작업 실행기에 청합니다. 곧바로 청하면 "프라이데이를 끕니다"라는 답을
들려주기 전에 모두 내려가므로, 잠시 기다린 뒤에 청하고 명령에는 바로 답합니다.
"""

import asyncio
import logging
from collections.abc import Awaitable, Callable

from agent.control.ports import ControlError
from shared.protocol.host_control import ControlErrorCode, NoArguments
from shared.protocol.host_quit import FridayQuitData

logger = logging.getLogger(__name__)

# 끝낸다는 답을 들려줄 시간(초). 답을 짓고 읽어 주는 데 보통 몇 초가 걸립니다.
DEFAULT_QUIT_DELAY_SECONDS = 8.0

_NOT_CONNECTED = (
    "작업 실행기에 붙어 있지 않아 프라이데이를 끝내지 못합니다. 트레이의 종료를 써 주세요."
)


class QuitControl:
    """
    프라이데이를 끝내는 명령의 처리기.

    @param request_quit: 작업 실행기에 끝내 달라고 청하는 함수. 청을 보냈으면 True
    @param is_connected: 작업 실행기에 붙어 있는지 알려 주는 함수
    @param delay_seconds: 명령에 답한 뒤 끝내 달라고 청하기까지 기다리는 시간(초)
    @param sleep: 기다리는 함수(시험에서 바꿉니다)
    """

    def __init__(
        self,
        request_quit: Callable[[], Awaitable[bool]],
        is_connected: Callable[[], bool],
        *,
        delay_seconds: float = DEFAULT_QUIT_DELAY_SECONDS,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        self._request_quit = request_quit
        self._is_connected = is_connected
        self._delay_seconds = delay_seconds
        self._sleep = sleep
        self._pending: asyncio.Task[None] | None = None

    async def quit(self, arguments: NoArguments) -> FridayQuitData:
        """
        잠시 뒤에 프라이데이를 끝내기로 하고 바로 답합니다. 이미 끝내기로 했으면 다시 청하지 않습니다.

        @param arguments: 인자 없음
        @returns: 몇 초 뒤에 끝내는지
        @raises ControlError: 작업 실행기에 붙어 있지 않을 때
        """
        if not self._is_connected():
            raise ControlError(ControlErrorCode.FAILED, _NOT_CONNECTED)
        if self._pending is None or self._pending.done():
            self._pending = asyncio.create_task(self._quit_later())
        return FridayQuitData(delay_seconds=self._delay_seconds)

    async def _quit_later(self) -> None:
        await self._sleep(self._delay_seconds)
        if not await self._request_quit():
            logger.warning("작업 실행기와의 연결이 끊겨 종료를 청하지 못했습니다")
