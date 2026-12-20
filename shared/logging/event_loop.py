"""
@file event_loop.py
@description 로깅 — 상대가 먼저 끊은 연결을 정리하다 나는 이벤트 루프의 오류를 역추적 없이 넘깁니다.
@module shared.logging.event_loop

Windows의 이벤트 루프(Proactor)는 상대가 연결을 먼저 끊으면 소켓을 닫다가 ConnectionResetError(WinError 10054)를
내고, 처리기가 없으면 "Exception in callback _ProactorBasePipeTransport._call_connection_lost"를 역추적과 함께
ERROR로 남깁니다. 요청은 이미 끝난 뒤라 할 일이 없는 오류인데, 작업이 끝날 때마다 쌓여 진짜 오류를 가립니다.
"""

import asyncio
import logging
from typing import Any

logger = logging.getLogger(__name__)

# 연결이 끊긴 뒤의 정리를 맡는 이벤트 루프 안쪽 함수의 이름.
_CONNECTION_LOST_CALLBACK = "_call_connection_lost"


def is_closed_connection_noise(context: dict[str, Any]) -> bool:
    """
    이벤트 루프가 알린 오류가 '상대가 먼저 끊은 연결을 정리하다 난 것'인지 봅니다.

    @param context: 이벤트 루프가 오류 처리기에 넘기는 값
    @returns: 연결을 정리하는 콜백에서 난 ConnectionResetError면 True
    """
    if not isinstance(context.get("exception"), ConnectionResetError):
        return False
    return _CONNECTION_LOST_CALLBACK in repr(context.get("handle"))


def quiet_closed_connections(loop: asyncio.AbstractEventLoop) -> None:
    """
    상대가 먼저 끊은 연결의 정리 오류를 역추적 없이 넘기도록 이벤트 루프에 처리기를 답니다.

    그 밖의 오류는 전에 달려 있던 처리기(없으면 이벤트 루프의 기본 처리)에 그대로 넘깁니다.

    @param loop: 처리기를 달 이벤트 루프
    """
    previous = loop.get_exception_handler()

    def handle(current_loop: asyncio.AbstractEventLoop, context: dict[str, Any]) -> None:
        # 1) 끊긴 연결의 정리 오류는 한 줄만 남깁니다.
        if is_closed_connection_noise(context):
            logger.debug("상대가 먼저 끊은 연결을 정리했습니다.")
            return
        # 2) 그 밖의 오류는 전과 같이 처리합니다.
        if previous is not None:
            previous(current_loop, context)
            return
        current_loop.default_exception_handler(context)

    loop.set_exception_handler(handle)
