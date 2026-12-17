"""
@file test_operating_mark_service.py
@description 조작 중인 창의 표시(UI-16)가 스트림으로 나가고, 정해 둔 시간 뒤에 지워지는지 확인합니다.
@module backend.tests.test_operating_mark_service
"""

import asyncio

from backend.app.schemas.voice_status import EVENT_OPERATING, OperatingStatus
from backend.app.services.operating_mark_service import OperatingMarkService
from backend.app.services.status_stream_service import StatusStreamService
from shared.protocol.host_control import ScreenRect

_RECT = ScreenRect(left=-1920, top=120, width=960, height=1040)
_WAIT_SECONDS = 2.0


class _Watcher:
    """상태 스트림에서 조작 중인 창의 값만 차례로 받아 보는 구독자."""

    def __init__(self, stream: StatusStreamService) -> None:
        self._events = stream.subscribe(heartbeat_seconds=_WAIT_SECONDS)

    async def next(self) -> OperatingStatus:
        async with asyncio.timeout(_WAIT_SECONDS):
            async for event in self._events:
                if event is not None and event.name == EVENT_OPERATING:
                    assert isinstance(event.payload, OperatingStatus)
                    return event.payload
        raise AssertionError("스트림이 끝났습니다")

    async def aclose(self) -> None:
        await self._events.aclose()


async def test_nothing_is_shown_at_first() -> None:
    stream = StatusStreamService()
    OperatingMarkService(stream=stream, hold_seconds=4)
    watcher = _Watcher(stream)

    first = await watcher.next()
    await watcher.aclose()

    assert first.window is None


async def test_shown_window_is_cleared_after_the_hold() -> None:
    stream = StatusStreamService()
    mark = OperatingMarkService(stream=stream, hold_seconds=0.05)
    watcher = _Watcher(stream)
    await watcher.next()

    mark.show("chrome.exe", _RECT)
    shown = await watcher.next()
    cleared = await watcher.next()
    await watcher.aclose()

    # 주 모니터의 왼쪽에 놓인 모니터(음수 좌표)의 창도 그대로 알립니다.
    assert shown.window is not None
    assert (shown.window.name, shown.window.left, shown.window.top) == ("chrome.exe", -1920, 120)
    assert (shown.window.width, shown.window.height) == (960, 1040)
    assert cleared.window is None


async def test_a_newer_window_replaces_the_older_and_restarts_the_hold() -> None:
    stream = StatusStreamService()
    mark = OperatingMarkService(stream=stream, hold_seconds=0.2)
    watcher = _Watcher(stream)
    await watcher.next()

    mark.show("chrome.exe", _RECT)
    first = await watcher.next()
    await asyncio.sleep(0.12)
    mark.show("WINWORD.EXE", _RECT)
    second = await watcher.next()
    # 처음 것의 시간이 다 됐을 때에도, 새로 알린 창은 남아 있어야 합니다.
    await asyncio.sleep(0.12)
    late = _Watcher(stream)
    current = await late.next()
    await late.aclose()
    cleared = await watcher.next()
    await watcher.aclose()

    assert first.window is not None and first.window.name == "chrome.exe"
    assert second.window is not None and second.window.name == "WINWORD.EXE"
    assert current.window is not None and current.window.name == "WINWORD.EXE"
    assert cleared.window is None


async def test_late_subscribers_see_the_window_that_is_shown_now() -> None:
    stream = StatusStreamService()
    mark = OperatingMarkService(stream=stream, hold_seconds=_WAIT_SECONDS)

    mark.show("Notepad.exe", _RECT)
    watcher = _Watcher(stream)
    current = await watcher.next()
    mark.clear()
    cleared = await watcher.next()
    await watcher.aclose()
    await mark.aclose()

    assert current.window is not None and current.window.name == "Notepad.exe"
    assert cleared.window is None


async def test_zero_hold_turns_the_mark_off() -> None:
    stream = StatusStreamService()
    mark = OperatingMarkService(stream=stream, hold_seconds=0)

    mark.show("chrome.exe", _RECT)
    watcher = _Watcher(stream)
    current = await watcher.next()
    await watcher.aclose()

    assert current.window is None


async def test_closing_stops_the_pending_clear() -> None:
    stream = StatusStreamService()
    mark = OperatingMarkService(stream=stream, hold_seconds=_WAIT_SECONDS)
    mark.show("chrome.exe", _RECT)

    await mark.aclose()

    # 기다리던 일이 남아 있지 않아야 백엔드가 바로 내려갑니다.
    pending = [task for task in asyncio.all_tasks() if task is not asyncio.current_task()]
    assert pending == []


async def test_a_held_window_stays_until_it_is_cleared() -> None:
    stream = StatusStreamService()
    mark = OperatingMarkService(stream=stream, hold_seconds=0.05)
    watcher = _Watcher(stream)
    await watcher.next()

    mark.hold("CalculatorApp.exe", _RECT)
    held = await watcher.next()
    # 정해 둔 시간이 지나도 지우지 않습니다(화면 조작은 그보다 오래 걸립니다).
    await asyncio.sleep(0.15)
    mark.clear()
    cleared = await watcher.next()
    await watcher.aclose()

    assert held.window is not None and held.window.name == "CalculatorApp.exe"
    assert cleared.window is None


async def test_holding_does_nothing_when_marks_are_turned_off() -> None:
    stream = StatusStreamService()
    mark = OperatingMarkService(stream=stream, hold_seconds=0)
    watcher = _Watcher(stream)
    await watcher.next()

    mark.hold("CalculatorApp.exe", _RECT)
    mark.clear()
    after = await watcher.next()
    await watcher.aclose()

    assert after.window is None
