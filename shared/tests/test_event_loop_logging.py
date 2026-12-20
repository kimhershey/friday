"""
@file test_event_loop_logging.py
@description 상대가 먼저 끊은 연결의 정리 오류만 조용히 넘기고, 그 밖의 이벤트 루프 오류는 그대로 알리는지 확인합니다.
@module shared.tests.test_event_loop_logging
"""

import asyncio
from typing import Any

from shared.logging.event_loop import is_closed_connection_noise, quiet_closed_connections


class _Transport:
    """Windows 이벤트 루프의 연결 정리 콜백과 같은 이름의 함수를 가진 가짜."""

    def _call_connection_lost(self, _error: Exception | None) -> None:
        raise ConnectionResetError(10054, "현재 연결은 원격 호스트에 의해 강제로 끊겼습니다")


def _other_callback() -> None:
    raise ConnectionResetError(10054, "다른 곳에서 난 오류")


async def _reported_after(callback: Any, *args: Any) -> list[dict[str, Any]]:
    """콜백을 이벤트 루프에서 돌리고, 조용히 넘기지 않은 오류를 모아 돌려줍니다."""
    loop = asyncio.get_running_loop()
    reported: list[dict[str, Any]] = []
    loop.set_exception_handler(lambda _loop, context: reported.append(context))
    quiet_closed_connections(loop)
    loop.call_soon(callback, *args)
    await asyncio.sleep(0)
    await asyncio.sleep(0)
    return reported


async def test_a_reset_while_closing_a_connection_is_passed_over() -> None:
    reported = await _reported_after(_Transport()._call_connection_lost, None)

    assert reported == []


async def test_other_loop_errors_still_reach_the_earlier_handler() -> None:
    reported = await _reported_after(_other_callback)

    assert len(reported) == 1
    assert isinstance(reported[0]["exception"], ConnectionResetError)


def test_only_a_reset_in_the_connection_lost_callback_counts() -> None:
    loop = asyncio.new_event_loop()
    try:
        handle = loop.call_soon(_Transport()._call_connection_lost, None)
        reset = ConnectionResetError(10054, "끊김")

        assert is_closed_connection_noise({"exception": reset, "handle": handle})
        assert not is_closed_connection_noise({"exception": ValueError("x"), "handle": handle})
        assert not is_closed_connection_noise({"exception": reset})
        handle.cancel()
    finally:
        loop.close()
