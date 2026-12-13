"""
@file window_layout.py
@description PC 제어와 조회(HST-CTL-02) — 창을 화면의 어디에 얼마만 하게 둘지 셈합니다(PC-07).
@module agent.control.window_layout

운영체제를 건드리지 않는 셈만 있습니다. 자리는 모든 모니터를 잇는 하나의 좌표계(실제 화소)입니다.
"""

from collections.abc import Sequence

from shared.protocol.host_control import ScreenRect, WindowPlacement

# 화면의 반이나 사분의 일에 붙이는 배치와, 그때 차지하는 칸(가로 칸, 세로 칸).
# 가로 칸이 None이면 전체 너비, 세로 칸이 None이면 전체 높이입니다.
_LEFT, _RIGHT, _TOP, _BOTTOM = 0, 1, 0, 1
_SNAPS: dict[WindowPlacement, tuple[int | None, int | None]] = {
    WindowPlacement.LEFT: (_LEFT, None),
    WindowPlacement.RIGHT: (_RIGHT, None),
    WindowPlacement.TOP: (None, _TOP),
    WindowPlacement.BOTTOM: (None, _BOTTOM),
    WindowPlacement.TOP_LEFT: (_LEFT, _TOP),
    WindowPlacement.TOP_RIGHT: (_RIGHT, _TOP),
    WindowPlacement.BOTTOM_LEFT: (_LEFT, _BOTTOM),
    WindowPlacement.BOTTOM_RIGHT: (_RIGHT, _BOTTOM),
}


def is_snap(placement: WindowPlacement) -> bool:
    """화면의 반이나 사분의 일에 붙이는 배치인지 봅니다."""
    return placement in _SNAPS


def snap_rect(placement: WindowPlacement, area: ScreenRect) -> ScreenRect:
    """
    화면의 반이나 사분의 일에 붙일 때의 자리를 셈합니다.

    @param placement: 붙이는 배치(왼쪽, 오른쪽, 위쪽, 아래쪽 절반과 네 귀퉁이)
    @param area: 창이 있는 모니터에서 작업 표시줄을 뺀 자리
    @returns: 창이 차지할 자리. 홀수 화소는 오른쪽과 아래쪽 칸이 가져가 틈이 생기지 않습니다.
    @raises ValueError: 붙이는 배치가 아닐 때
    """
    if placement not in _SNAPS:
        raise ValueError(f"붙이는 배치가 아닙니다: {placement}")
    column, row = _SNAPS[placement]

    # 1) 가로: 왼쪽 칸은 반, 오른쪽 칸은 나머지. 나누지 않으면 전체 너비.
    left, width = area.left, area.width
    if column is not None:
        left_width = area.width // 2
        left = area.left if column == _LEFT else area.left + left_width
        width = left_width if column == _LEFT else area.width - left_width

    # 2) 세로: 반으로 나누지 않으면 전체 높이.
    if row is None:
        return ScreenRect(left=left, top=area.top, width=width, height=area.height)
    top_height = area.height // 2
    top = area.top if row == _TOP else area.top + top_height
    height = top_height if row == _TOP else area.height - top_height
    return ScreenRect(left=left, top=top, width=width, height=height)


def centered_rect(frame: ScreenRect, area: ScreenRect) -> ScreenRect:
    """
    창을 크기는 그대로 두고 모니터의 가운데로 옮길 때의 자리를 셈합니다.

    @param frame: 창의 지금 자리
    @param area: 창이 있는 모니터에서 작업 표시줄을 뺀 자리
    @returns: 가운데의 자리. 모니터보다 큰 창은 모니터에 맞게 줄입니다.
    """
    width = min(frame.width, area.width)
    height = min(frame.height, area.height)
    left = area.left + (area.width - width) // 2
    top = area.top + (area.height - height) // 2
    return ScreenRect(left=left, top=top, width=width, height=height)


def _overlap(first: ScreenRect, second: ScreenRect) -> int:
    """두 네모가 겹치는 넓이."""
    width = min(first.left + first.width, second.left + second.width) - max(first.left, second.left)
    height = min(first.top + first.height, second.top + second.height) - max(first.top, second.top)
    return max(width, 0) * max(height, 0)


def _distance(frame: ScreenRect, area: ScreenRect) -> int:
    """창의 가운데와 모니터의 가운데 사이의 거리(견주는 데만 씁니다)."""
    across = (frame.left + frame.width // 2) - (area.left + area.width // 2)
    down = (frame.top + frame.height // 2) - (area.top + area.height // 2)
    return across * across + down * down


def area_index(frame: ScreenRect, areas: Sequence[ScreenRect]) -> int:
    """
    창이 어느 모니터에 있는지 고릅니다. 가장 많이 걸친 모니터, 어디에도 걸치지 않았으면 가장 가까운 모니터입니다.

    @param frame: 창의 자리
    @param areas: 모니터들의 자리(하나 이상)
    @returns: 모니터의 차례(areas에서의 자리)
    """
    overlaps = [_overlap(frame, area) for area in areas]
    if max(overlaps) > 0:
        return overlaps.index(max(overlaps))
    distances = [_distance(frame, area) for area in areas]
    return distances.index(min(distances))


def _scaled(offset: int, length: int, source: int, target: int) -> tuple[int, int]:
    """한 방향의 자리와 길이를 다른 모니터의 크기에 맞게 옮깁니다. 모니터 밖으로 나가지 않게 줄입니다."""
    if source <= 0:
        return 0, min(length, target)
    new_length = min(max(length * target // source, 1), target)
    new_offset = min(max(offset * target // source, 0), target - new_length)
    return new_offset, new_length


def carried_rect(frame: ScreenRect, source: ScreenRect, target: ScreenRect) -> ScreenRect:
    """
    창을 다른 모니터로 옮길 때의 자리를 셈합니다. 모니터 안에서의 자리와 크기의 비율을 지킵니다.

    @param frame: 창의 지금 자리
    @param source: 창이 있는 모니터의 자리
    @param target: 옮겨 갈 모니터의 자리
    @returns: 옮겨 간 뒤의 자리(옮겨 갈 모니터 안에 들어옴)
    """
    left, width = _scaled(frame.left - source.left, frame.width, source.width, target.width)
    top, height = _scaled(frame.top - source.top, frame.height, source.height, target.height)
    return ScreenRect(left=target.left + left, top=target.top + top, width=width, height=height)
