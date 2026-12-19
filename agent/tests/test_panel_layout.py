"""
@file test_panel_layout.py
@description 표시 창 관리(HST-STAT-04) — 판마다 따로 띄운 작은 창의 자리와 크기를 정하는 계산을 확인합니다(UX-01~03).
@module agent.tests.test_panel_layout
"""

import pytest

from agent.status.panel_layout import (
    MAX_DRAG_RECTS,
    STACK_GAP,
    DragRegions,
    HomeAlign,
    MonitorArea,
    PanelFrame,
    PanelHome,
    layout_panels,
    panel_size,
    parse_drag_regions,
    parse_panel_frame,
    place_panels,
)
from shared.protocol.host_control import ScreenRect

# 사용자의 PC와 같은 모양: 주 모니터는 배율 150퍼센트, 둘째 모니터는 그 왼쪽에 세로로 놓인 배율 100퍼센트.
_MAIN = MonitorArea(rect=ScreenRect(left=0, top=0, width=3840, height=2088), scale=1.5)
_LEFT = MonitorArea(rect=ScreenRect(left=-1080, top=0, width=1080, height=1872), scale=1.0)


def _area_at(x: int, y: int) -> MonitorArea | None:
    for area in (_MAIN, _LEFT):
        if area.contains(x, y):
            return area
    return None


def _near_at(x: int, y: int) -> MonitorArea | None:
    def distance(area: MonitorArea) -> int:
        rect = area.rect
        across = max(rect.left - x, 0, x - (rect.left + rect.width - 1))
        down = max(rect.top - y, 0, y - (rect.top + rect.height - 1))
        return across + down

    return min((_MAIN, _LEFT), key=distance)


def _frame(
    name: str,
    *,
    width: int = 300,
    height: int = 200,
    home: PanelHome | None = None,
    place: tuple[int, int] | None = None,
) -> PanelFrame:
    chosen = home if home is not None else PanelHome(align=HomeAlign.LEFT, x=28, y=28)
    return PanelFrame(name=name, width=width, height=height, home=chosen, place=place)


# ── 화면이 알린 것 읽기 ─────────────────────────────────────


def test_a_frame_report_is_read_with_its_home_and_place() -> None:
    frame = parse_panel_frame(
        {
            "name": "chat",
            "width": 380.4,
            "height": 512,
            "home": {"align": "right", "x": 28, "y": 96, "stack": "right", "order": 2},
            "place": {"x": -900, "y": 40},
            "focus": True,
        }
    )

    assert frame == PanelFrame(
        name="chat",
        width=380,
        height=512,
        home=PanelHome(align=HomeAlign.RIGHT, x=28, y=96, stack="right", order=2),
        place=(-900, 40),
        takes_focus=True,
    )


def test_a_frame_without_a_place_or_focus_stays_at_home_and_takes_no_focus() -> None:
    frame = parse_panel_frame(
        {"name": "system", "width": 300, "height": 0, "home": {"align": "left"}, "place": None}
    )

    assert frame is not None
    assert frame.place is None
    assert not frame.takes_focus
    assert frame.is_empty


@pytest.mark.parametrize(
    "payload",
    [
        None,
        [],
        {"name": "Chat", "width": 1, "height": 1, "home": {"align": "left"}},
        {"name": "chat", "width": -1, "height": 1, "home": {"align": "left"}},
        {"name": "chat", "width": 1, "height": 20_000, "home": {"align": "left"}},
        {"name": "chat", "width": True, "height": 1, "home": {"align": "left"}},
        {"name": "chat", "width": float("nan"), "height": 1, "home": {"align": "left"}},
        {"name": "chat", "width": 1, "height": 1, "home": {"align": "top"}},
        {"name": "chat", "width": 1, "height": 1, "home": {"align": None}},
        {"name": "chat", "width": 1, "height": 1, "home": {"align": "left", "stack": "A B"}},
        {"name": "chat", "width": 1, "height": 1, "home": {"align": "left"}, "place": {"x": 1}},
        {"name": "chat", "width": 1, "height": 1, "home": {"align": "left"}, "place": "here"},
        {
            "name": "chat",
            "width": 1,
            "height": 1,
            "home": {"align": "left"},
            "place": {"x": 1_000_000, "y": 0},
        },
    ],
)
def test_a_malformed_frame_report_is_dropped(payload: object) -> None:
    assert parse_panel_frame(payload) is None


def test_drag_regions_are_read_and_empty_ones_are_left_out() -> None:
    regions = parse_drag_regions(
        {"handles": [[0, 0, 300, 36], [0, 0, 0, 36]], "holes": [[270, 6, 24, 24]]}
    )

    assert regions == DragRegions(
        handles=((0.0, 0.0, 300.0, 36.0),), holes=((270.0, 6.0, 24.0, 24.0),)
    )


@pytest.mark.parametrize(
    "payload",
    [
        None,
        {"handles": "all"},
        {"handles": [[0, 0, 300]]},
        {"handles": [[0, 0, "300", 36]]},
        {"handles": [[0, 0, 1, 1]] * (MAX_DRAG_RECTS + 1)},
    ],
)
def test_malformed_drag_regions_are_dropped(payload: object) -> None:
    assert parse_drag_regions(payload) is None


def test_a_press_drags_only_on_a_handle_and_not_on_its_buttons() -> None:
    regions = DragRegions(handles=((0, 0, 300, 36),), holes=((270, 6, 24, 24),))

    assert regions.hits(10, 10)
    assert not regions.hits(280, 10)
    assert not regions.hits(10, 40)
    assert not DragRegions().hits(10, 10)


# ── 자리와 크기 정하기 ───────────────────────────────────────


def test_an_unmoved_window_sits_at_its_home_in_real_pixels() -> None:
    rects = layout_panels({"panel-system": _frame("system")}, _MAIN, _area_at)

    # CSS 화소의 길이에 주 모니터의 배율 1.5를 곱합니다.
    assert rects == {"panel-system": ScreenRect(left=42, top=42, width=450, height=300)}


def test_a_right_aligned_home_is_measured_from_the_right_edge() -> None:
    home = PanelHome(align=HomeAlign.RIGHT, x=28, y=28)

    rects = layout_panels({"panel-dock": _frame("dock", width=100, home=home)}, _MAIN, _area_at)

    assert rects["panel-dock"] == ScreenRect(left=3840 - 42 - 150, top=42, width=150, height=300)


def test_a_centered_home_is_in_the_middle_of_the_monitor() -> None:
    home = PanelHome(align=HomeAlign.CENTER)

    rects = layout_panels(
        {"panel-float": _frame("menu", width=400, height=400, home=home)}, _MAIN, _area_at
    )

    assert rects["panel-float"] == ScreenRect(left=1620, top=744, width=600, height=600)


def test_windows_in_one_stack_follow_each_other_downward() -> None:
    frames = {
        "panel-recent": _frame(
            "recent", home=PanelHome(align=HomeAlign.LEFT, x=28, y=28, stack="left", order=2)
        ),
        "panel-system": _frame(
            "system", home=PanelHome(align=HomeAlign.LEFT, x=28, y=28, stack="left", order=1)
        ),
    }

    rects = layout_panels(frames, _MAIN, _area_at)

    assert rects["panel-system"].top == 42
    # 위 창의 아래 끝에서 틈만큼 띄웁니다.
    assert rects["panel-recent"].top == 42 + 300 + round(STACK_GAP * 1.5)


def test_a_window_with_a_home_of_its_own_is_measured_on_that_monitor() -> None:
    # 보조 모니터의 판은 보조 모니터에서, 그 모니터의 배율로 처음 자리를 잽니다.
    frames = {
        "panel-system": _frame(
            "system", home=PanelHome(align=HomeAlign.LEFT, x=24, y=84, stack="left")
        ),
        "panel-side_jobs": _frame(
            "side_jobs", home=PanelHome(align=HomeAlign.LEFT, x=24, y=84, stack="side_left")
        ),
        "panel-side_activity": _frame(
            "side_activity", home=PanelHome(align=HomeAlign.RIGHT, x=24, y=84, stack="side_right")
        ),
    }
    homes = {"panel-side_jobs": _LEFT, "panel-side_activity": _LEFT}

    spots = place_panels(frames, _MAIN, _area_at, homes=homes)

    assert spots["panel-system"].rect == ScreenRect(left=36, top=126, width=450, height=300)
    assert spots["panel-side_jobs"].rect == ScreenRect(left=-1056, top=84, width=300, height=200)
    assert spots["panel-side_jobs"].scale == 1.0
    assert spots["panel-side_activity"].rect == ScreenRect(left=-324, top=84, width=300, height=200)


def test_stacks_of_the_same_name_on_two_monitors_do_not_push_each_other() -> None:
    home = PanelHome(align=HomeAlign.LEFT, x=24, y=84, stack="left")
    frames = {
        "panel-system": _frame("system", home=home),
        "panel-other": _frame("other", home=home),
    }

    rects = layout_panels(frames, _MAIN, _area_at, homes={"panel-other": _LEFT})

    # 다른 모니터의 같은 이름의 쌓음에 밀려 내려가지 않습니다.
    assert rects["panel-system"].top == 126
    assert rects["panel-other"].top == 84


def test_an_empty_window_is_not_shown_and_leaves_no_gap_in_its_stack() -> None:
    frames = {
        "panel-system": _frame(
            "system", height=0, home=PanelHome(align=HomeAlign.LEFT, x=28, y=28, stack="left")
        ),
        "panel-recent": _frame(
            "recent", home=PanelHome(align=HomeAlign.LEFT, x=28, y=28, stack="left", order=1)
        ),
    }

    rects = layout_panels(frames, _MAIN, _area_at)

    assert set(rects) == {"panel-recent"}
    assert rects["panel-recent"].top == 42


def test_a_moved_window_leaves_its_stack_and_uses_the_scale_of_its_monitor() -> None:
    frames = {
        "panel-system": _frame(
            "system",
            place=(-900, 100),
            home=PanelHome(align=HomeAlign.LEFT, x=28, y=28, stack="left", order=1),
        ),
        "panel-recent": _frame(
            "recent", home=PanelHome(align=HomeAlign.LEFT, x=28, y=28, stack="left", order=2)
        ),
    }

    rects = layout_panels(frames, _MAIN, _area_at)

    # 왼쪽 모니터는 배율이 100퍼센트라 CSS 화소 그대로입니다.
    assert rects["panel-system"] == ScreenRect(left=-900, top=100, width=300, height=200)
    # 남은 창은 쌓음의 맨 위로 올라옵니다.
    assert rects["panel-recent"].top == 42


def test_a_window_whose_monitor_is_gone_returns_home() -> None:
    rects = layout_panels({"panel-chat": _frame("chat", place=(9000, 100))}, _MAIN, _area_at)

    assert rects["panel-chat"] == ScreenRect(left=42, top=42, width=450, height=300)


def test_a_window_pushed_a_little_past_the_left_edge_stays_where_it_was_put() -> None:
    # 왼쪽 위 귀퉁이는 어느 모니터에도 없지만, 창은 왼쪽 모니터에 걸쳐 있습니다.
    frames = {"panel-chat": _frame("chat", place=(-1100, 300))}

    rects = layout_panels(frames, _MAIN, _area_at, _near_at)

    assert rects["panel-chat"] == ScreenRect(left=-1100, top=300, width=300, height=200)


def test_a_window_pushed_above_the_top_edge_is_brought_down_on_the_same_monitor() -> None:
    frames = {"panel-chat": _frame("chat", place=(500, -30))}

    rects = layout_panels(frames, _MAIN, _area_at, _near_at)

    assert rects["panel-chat"] == ScreenRect(left=500, top=0, width=450, height=300)


def test_a_window_far_from_every_monitor_returns_home_even_with_a_nearest_monitor() -> None:
    frames = {"panel-chat": _frame("chat", place=(9000, 100))}

    rects = layout_panels(frames, _MAIN, _area_at, _near_at)

    assert rects["panel-chat"] == ScreenRect(left=42, top=42, width=450, height=300)


def test_a_moved_window_keeps_its_title_bar_within_reach() -> None:
    frames = {
        "low": _frame("system", place=(100, 2080)),
        "far": _frame("recent", place=(3835, 100)),
    }

    rects = layout_panels(frames, _MAIN, _area_at)

    # 아래로는 제목 줄 높이(40 CSS 화소), 옆으로는 80 CSS 화소가 모니터 안에 남습니다.
    assert rects["low"].top == 2088 - 60
    assert rects["far"].left == 3840 - 120


def test_a_tall_stack_is_pulled_up_instead_of_running_off_the_monitor() -> None:
    home = PanelHome(align=HomeAlign.LEFT, x=28, y=1300)

    rects = layout_panels({"panel-chat": _frame("chat", height=400, home=home)}, _MAIN, _area_at)

    assert rects["panel-chat"].top == 2088 - 600


# ── 창의 크기를 정한 배율 ───────────────────────────────────


def test_each_window_carries_the_scale_of_the_monitor_its_corner_is_on() -> None:
    frames = {
        "home": _frame("system"),
        "left": _frame("chat", place=(-500, 300)),
        # 왼쪽 위 귀퉁이는 왼쪽 모니터에 있고 창의 대부분은 주 모니터에 걸쳐 있습니다.
        "across": _frame("recent", place=(-100, 300)),
    }

    spots = place_panels(frames, _MAIN, _area_at, _near_at)

    assert spots["home"].scale == 1.5
    assert spots["left"].scale == 1.0
    assert spots["across"].scale == 1.0
    assert spots["across"].rect == ScreenRect(left=-100, top=300, width=300, height=200)


def test_the_size_of_a_window_follows_the_scale() -> None:
    frame = _frame("recent", width=250, height=69)

    assert panel_size(frame, 1.5) == (375, 104)
    assert panel_size(frame, 1.0) == (250, 69)


def test_a_half_pixel_is_rounded_up_so_the_last_edge_is_not_cut() -> None:
    # 배율 150퍼센트에서 홀수 길이는 반 화소로 떨어집니다(593 × 1.5 = 889.5).
    frame = _frame("chat", width=593, height=297)

    assert panel_size(frame, 1.5) == (890, 446)
    assert panel_size(frame, 1.25) == (742, 372)
