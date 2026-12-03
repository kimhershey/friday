"""
@file rects.py
@description 화면(HST-SCR) — 화면 위의 네모를 다루는 계산입니다(합치기, 겹침, 가운데).
@module agent.screen.rects
"""

from collections.abc import Sequence

from shared.protocol.host_control import ScreenRect


def union(rects: Sequence[ScreenRect]) -> ScreenRect:
    """
    네모들을 모두 담는 가장 작은 네모를 셉니다.

    @param rects: 네모들(하나 이상)
    @raises ValueError: 네모가 없을 때
    """
    if not rects:
        raise ValueError("합칠 네모가 없습니다")
    left = min(rect.left for rect in rects)
    top = min(rect.top for rect in rects)
    right = max(rect.left + rect.width for rect in rects)
    bottom = max(rect.top + rect.height for rect in rects)
    return ScreenRect(left=left, top=top, width=right - left, height=bottom - top)


def intersects(first: ScreenRect, second: ScreenRect) -> bool:
    """두 네모가 넓이를 가지고 겹치는지 봅니다."""
    overlaps_x = first.left < second.left + second.width and second.left < first.left + first.width
    overlaps_y = first.top < second.top + second.height and second.top < first.top + first.height
    return overlaps_x and overlaps_y


def center(rect: ScreenRect) -> tuple[int, int]:
    """네모의 가운데 자리를 셉니다."""
    return rect.left + rect.width // 2, rect.top + rect.height // 2


def contains(rect: ScreenRect, point: tuple[int, int]) -> bool:
    """자리가 네모 안에 있는지 봅니다."""
    x, y = point
    return rect.left <= x < rect.left + rect.width and rect.top <= y < rect.top + rect.height
