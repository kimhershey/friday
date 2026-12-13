"""
@file test_quit_control.py
@description 말이나 글로 한 "프라이데이 종료"를 작업 실행기에 청하는 처리기(HST-LINK)를 확인합니다.
@module agent.tests.test_quit_control

기다림은 시험이 풀어 주는 가짜로 바꿔, 답을 먼저 하고 청은 기다린 뒤에 보내는지 봅니다.
"""

import asyncio

import pytest

from agent.control.ports import ControlError
from agent.link.quit_control import QuitControl
from shared.protocol.host_control import NoArguments


class _Scheduler:
    def __init__(self, *, is_connected: bool = True) -> None:
        self.is_connected = is_connected
        self.quits = 0

    async def request_quit(self) -> bool:
        self.quits += 1
        return self.is_connected


class _Gate:
    """기다림을 시험이 풀어 줄 때까지 붙잡아 둡니다."""

    def __init__(self) -> None:
        self.waited: list[float] = []
        self.release = asyncio.Event()

    async def sleep(self, seconds: float) -> None:
        self.waited.append(seconds)
        await self.release.wait()


def _control(scheduler: _Scheduler, gate: _Gate) -> QuitControl:
    return QuitControl(
        scheduler.request_quit,
        is_connected=lambda: scheduler.is_connected,
        delay_seconds=8,
        sleep=gate.sleep,
    )


async def test_answers_at_once_and_quits_after_the_delay() -> None:
    scheduler, gate = _Scheduler(), _Gate()
    control = _control(scheduler, gate)

    result = await control.quit(NoArguments())
    await asyncio.sleep(0)

    # 끝낸다는 답을 들려줄 수 있게, 명령에는 바로 답하고 청은 기다린 뒤에 보냅니다.
    assert result.delay_seconds == 8
    assert (gate.waited, scheduler.quits) == ([8], 0)

    gate.release.set()
    for _ in range(3):
        await asyncio.sleep(0)
    assert scheduler.quits == 1


async def test_asking_twice_quits_once() -> None:
    scheduler, gate = _Scheduler(), _Gate()
    control = _control(scheduler, gate)

    await control.quit(NoArguments())
    await control.quit(NoArguments())
    gate.release.set()
    for _ in range(3):
        await asyncio.sleep(0)

    assert scheduler.quits == 1


async def test_refuses_without_the_scheduler() -> None:
    scheduler, gate = _Scheduler(is_connected=False), _Gate()

    with pytest.raises(ControlError, match="트레이의 종료"):
        await _control(scheduler, gate).quit(NoArguments())
    assert gate.waited == []
