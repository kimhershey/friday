"""
@file test_window_layout.py
@description 창 자리의 셈(HST-CTL-02)이 화면의 반과 사분의 일, 모니터 고르기, 다른 모니터로 옮기기를 바르게 하는지 확인합니다(PC-07).
@module agent.tests.test_window_layout
"""

import pytest

from agent.control.window_layout import (
    area_index,
    carried_rect,
    centered_rect,
    is_snap,
    snap_rect,
)
from shared.protocol.host_control import ScreenRect, WindowPlacement


def _rect(left: int, top: int, width: int, height: int) -> ScreenRect:
    return ScreenRect(left=left, top=top, width=width, height=height)


# 작업 표시줄을 뺀 주 모니터, 그 오른쪽의 더 큰 모니터, 주 모니터의 왼쪽 위에 놓인 세로 모니터.
_PRIMARY = _rect(0, 0, 1920, 1040)
_SECOND = _rect(1920, 0, 2560, 1400)
_PORTRAIT = _rect(-1080, -400, 1080, 1920)


@pytest.mark.parametrize(
    ("placement", "expected"),
    [
        (WindowPlacement.LEFT, _rect(0, 0, 960, 1040)),
        (WindowPlacement.RIGHT, _rect(960, 0, 960, 1040)),
        (WindowPlacement.TOP_LEFT, _rect(0, 0, 960, 520)),
        (WindowPlacement.TOP_RIGHT, _rect(960, 0, 960, 520)),
        (WindowPlacement.BOTTOM_LEFT, _rect(0, 520, 960, 520)),
        (WindowPlacement.BOTTOM_RIGHT, _rect(960, 520, 960, 520)),
    ],
)
def test_snaps_fill_halves_and_quarters(placement: WindowPlacement, expected: ScreenRect) -> None:
    assert snap_rect(placement, _PRIMARY) == expected


def test_snaps_follow_the_place_of_the_monitor() -> None:
    assert snap_rect(WindowPlacement.RIGHT, _SECOND) == _rect(3200, 0, 1280, 1400)
    assert snap_rect(WindowPlacement.TOP_LEFT, _PORTRAIT) == _rect(-1080, -400, 540, 960)


def test_odd_pixels_leave_no_gap_between_the_two_sides() -> None:
    area = _rect(0, 0, 1367, 729)

    left = snap_rect(WindowPlacement.TOP_LEFT, area)
    right = snap_rect(WindowPlacement.BOTTOM_RIGHT, area)

    assert left == _rect(0, 0, 683, 364)
    assert right == _rect(683, 364, 684, 365)


def test_only_the_side_placements_are_snaps() -> None:
    snaps = {placement for placement in WindowPlacement if is_snap(placement)}

    assert snaps == {
        WindowPlacement.LEFT,
        WindowPlacement.RIGHT,
        WindowPlacement.TOP_LEFT,
        WindowPlacement.TOP_RIGHT,
        WindowPlacement.BOTTOM_LEFT,
        WindowPlacement.BOTTOM_RIGHT,
        WindowPlacement.TOP,
        WindowPlacement.BOTTOM,
    }
    with pytest.raises(ValueError, match="붙이는 배치가 아닙니다"):
        snap_rect(WindowPlacement.MAXIMIZE, _PRIMARY)


def test_window_belongs_to_the_monitor_it_covers_most() -> None:
    areas = [_PRIMARY, _SECOND, _PORTRAIT]

    assert area_index(_rect(100, 100, 800, 600), areas) == 0
    # 두 모니터에 걸친 창은 더 많이 걸친 쪽.
    assert area_index(_rect(1500, 100, 1000, 600), areas) == 1
    assert area_index(_rect(-900, 0, 500, 500), areas) == 2
    # 어느 모니터에도 걸치지 않은 창(화면 밖)은 가장 가까운 쪽.
    assert area_index(_rect(5000, 200, 300, 300), areas) == 1
    assert area_index(_rect(200, 3000, 300, 300), areas) == 0


def test_carried_window_keeps_its_share_of_the_monitor() -> None:
    frame = _rect(480, 260, 960, 520)

    moved = carried_rect(frame, _PRIMARY, _SECOND)

    # 가로 1/4 자리에서 너비의 반, 세로 1/4 자리에서 높이의 반을 그대로 지킵니다.
    assert moved == _rect(1920 + 640, 350, 1280, 700)


def test_carried_window_never_leaves_the_target_monitor() -> None:
    # 주 모니터의 오른쪽 아래로 삐져나간 창.
    frame = _rect(1700, 900, 800, 600)

    moved = carried_rect(frame, _PRIMARY, _PORTRAIT)

    assert moved.left >= _PORTRAIT.left
    assert moved.top >= _PORTRAIT.top
    assert moved.left + moved.width <= _PORTRAIT.left + _PORTRAIT.width
    assert moved.top + moved.height <= _PORTRAIT.top + _PORTRAIT.height
    assert moved.width > 0
    assert moved.height > 0


def test_carried_window_fills_a_monitor_it_filled_before() -> None:
    assert carried_rect(_PRIMARY, _PRIMARY, _SECOND) == _SECOND


def test_centered_window_keeps_its_size_and_shrinks_only_to_fit() -> None:
    small = ScreenRect(left=10, top=10, width=800, height=600)
    huge = ScreenRect(left=0, top=0, width=5000, height=3000)

    assert centered_rect(small, _PRIMARY) == ScreenRect(left=560, top=220, width=800, height=600)
    assert centered_rect(huge, _PRIMARY) == _PRIMARY
