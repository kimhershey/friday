"""
@file display_fakes.py
@description 표시 창 관리(HST-STAT-04~06) 시험에서 쓰는 가짜 창, 가짜 모니터, 가짜 시계입니다.
@module agent.tests.display_fakes
"""

from collections.abc import Sequence

from agent.status.ports import DisplayWindow
from shared.protocol.host_control import ScreenRect


class FakeWindows:
    """받은 목록을 기억하는 가짜 표시 창. `is_broken`이면 목록을 받을 때 실패합니다."""

    def __init__(self) -> None:
        self.shown: list[tuple[DisplayWindow, ...]] = []
        self.is_started = False
        self.is_closed = False
        self.is_broken = False
        # 화면 캡처에서 뺄지를 바꾸라고 받은 값.
        self.capture_excluded: list[bool] = []
        # 판의 창을 늘 위에 둘지를 바꾸라고 받은 값.
        self.panels_on_top: list[bool] = []

    def start(self) -> None:
        self.is_started = True

    def show(self, windows: Sequence[DisplayWindow]) -> None:
        if self.is_broken:
            raise RuntimeError("창을 띄우지 못함")
        self.shown.append(tuple(windows))

    def set_capture_excluded(self, is_excluded: bool) -> None:
        self.capture_excluded.append(is_excluded)

    def set_panels_on_top(self, is_on_top: bool) -> None:
        self.panels_on_top.append(is_on_top)

    def close(self) -> None:
        self.is_closed = True


class FakeMonitors:
    """정해 둔 모니터를 내주는 가짜. `is_broken`이면 읽을 때 실패합니다."""

    def __init__(self, monitors: list[ScreenRect]) -> None:
        self.value = monitors
        self.is_broken = False

    def monitors(self) -> list[ScreenRect]:
        if self.is_broken:
            raise OSError("모니터를 읽지 못함")
        return list(self.value)


class FakeFullscreen:
    """전체 화면 프로그램이 앞에 있는지를 정해 둔 대로 답하는 가짜."""

    def __init__(self) -> None:
        self.value = False

    def is_busy(self) -> bool:
        return self.value


class FakeClock:
    """손으로 돌리는 시계."""

    def __init__(self) -> None:
        self.now = 100.0

    def __call__(self) -> float:
        return self.now
