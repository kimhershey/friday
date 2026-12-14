"""
@file test_display_options_control.py
@description 표시 창 관리(HST-STAT-04~06) — 표시 창의 설정을 알리고 바꾸는 명령의 처리기를 가짜 창으로 확인합니다(UI-12).
@module agent.tests.test_display_options_control
"""

from agent.status.display_director import DisplayDirector
from agent.status.display_options_control import DisplayOptionsControl
from agent.status.ports import TrayView
from agent.tests.display_fakes import FakeClock, FakeMonitors, FakeWindows
from shared.domain.display import MarkMonitor, ScreenMode
from shared.domain.voice import VoiceState
from shared.protocol.host_control import NoArguments, ScreenRect
from shared.protocol.host_display import (
    DisplayOptionsData,
    DisplayOptionsSetArguments,
    MonitorSize,
)

_PRIMARY = ScreenRect(left=0, top=0, width=2560, height=1440)
_QUIET_VIEW = TrayView(state=VoiceState.IDLE, is_muted=False, mode=ScreenMode.MINIMIZED)


def _director(windows: FakeWindows, *, over_fullscreen: bool = False) -> DisplayDirector:
    return DisplayDirector(
        windows=windows,
        monitors=FakeMonitors([_PRIMARY]),
        fullscreen=None,
        over_fullscreen=over_fullscreen,
        is_capture_excluded=True,
        mark_monitor=MarkMonitor.PRIMARY,
        survey_seconds=1.0,
        hide_delay_seconds=0.5,
        clock=FakeClock(),
    )


async def test_the_first_values_are_the_ones_the_director_started_with() -> None:
    control = DisplayOptionsControl(_director(FakeWindows(), over_fullscreen=True))

    data = await control.status(NoArguments())

    # 화면 캡처는 "뺄지"가 아니라 "넣을지"로 알립니다.
    assert data == DisplayOptionsData(
        over_fullscreen=True,
        capture_included=False,
        mark_monitor=MarkMonitor.PRIMARY,
        panels_on_top=True,
    )


async def test_the_monitors_are_listed_once_they_have_been_read() -> None:
    director = _director(FakeWindows())
    control = DisplayOptionsControl(director)

    # 모니터를 읽기 전에는 목록이 비어 있습니다.
    assert (await control.status(NoArguments())).monitors == ()

    # 상태를 한 번 살피면 꽂혀 있는 모니터들의 크기를 알립니다(UX-03). 주 모니터가 먼저입니다.
    director.update(_QUIET_VIEW, None)
    data = await control.status(NoArguments())

    assert data.monitors == (MonitorSize(width=2560, height=1440),)


async def test_only_the_given_items_change() -> None:
    windows = FakeWindows()
    director = _director(windows)
    control = DisplayOptionsControl(director)

    changed = await control.change(DisplayOptionsSetArguments(mark_monitor=MarkMonitor.SECOND))

    assert changed == DisplayOptionsData(
        over_fullscreen=False, capture_included=False, mark_monitor=MarkMonitor.SECOND
    )
    # 화면 캡처를 건드리지 않았으면 창을 띄우는 쪽에도 알리지 않습니다.
    assert windows.capture_excluded == []


async def test_keeping_panels_on_top_can_be_turned_off() -> None:
    windows = FakeWindows()
    director = _director(windows)
    control = DisplayOptionsControl(director)

    changed = await control.change(DisplayOptionsSetArguments(panels_on_top=False))

    assert not changed.panels_on_top
    assert windows.panels_on_top == [False]
    assert await control.status(NoArguments()) == changed


async def test_including_in_captures_reaches_the_windows() -> None:
    windows = FakeWindows()
    director = _director(windows)
    control = DisplayOptionsControl(director)

    changed = await control.change(
        DisplayOptionsSetArguments(over_fullscreen=True, capture_included=True)
    )

    assert changed.over_fullscreen
    assert changed.capture_included
    assert director.over_fullscreen
    assert windows.capture_excluded == [False]
    assert await control.status(NoArguments()) == changed
