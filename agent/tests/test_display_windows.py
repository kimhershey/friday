"""
@file test_display_windows.py
@description 표시 창 관리(HST-STAT-04~06) — 떠 있어야 할 창을 정하는 규칙, 창을 정해 알리는 쪽, 창을 주문에 맞추는 쪽을 가짜 도구로 확인합니다.
@module agent.tests.test_display_windows
"""

import json
import sys
from collections.abc import Sequence

import pytest

from agent.status.display_director import DisplayDirector
from agent.status.display_host import WindowReconciler, serve
from agent.status.display_messages import (
    DisplayAddresses,
    DisplayOrders,
    WindowOrder,
    panel_key,
)
from agent.status.display_plan import DisplayInputs, arrange_monitors, is_called, plan_windows
from agent.status.ports import DisplayWindow, TrayView, WindowKind
from agent.status.webview2_windows import build_window_host
from agent.status.window_backend import DISPLAY_WINDOW_CLASS
from agent.status.windows_fullscreen import (
    build_fullscreen_probe,
    is_busy_state,
    is_fullscreen_window,
)
from agent.tests.display_fakes import FakeClock, FakeFullscreen, FakeMonitors, FakeWindows
from shared.domain.display import (
    PANEL_WINDOW_IDS,
    SIDE_PANEL_WINDOW_IDS,
    MarkMonitor,
    ScreenMode,
    SecondaryView,
)
from shared.domain.voice import ListeningState, VoiceState
from shared.protocol.host_control import ScreenRect

_PRIMARY = ScreenRect(left=0, top=0, width=2560, height=1440)
_SECOND = ScreenRect(left=2560, top=0, width=1920, height=1080)
_MAIN_TOKEN = "m" * 43
_OVERLAY_TOKEN = "o" * 43


def _visible(windows: Sequence[DisplayWindow]) -> dict[str, bool]:
    return {window.key: window.is_visible for window in windows}


def _plan(
    mode: ScreenMode,
    *,
    called: bool,
    monitors: tuple[ScreenRect, ...] = (_PRIMARY, _SECOND),
    busy: bool = False,
    over_fullscreen: bool = False,
    secondary: SecondaryView = SecondaryView.NONE,
    panels: bool = False,
    set_aside: bool = False,
) -> tuple[DisplayWindow, ...]:
    inputs = DisplayInputs(
        mode=mode,
        is_called=called,
        monitors=monitors,
        is_fullscreen_busy=busy,
        secondary=secondary,
        uses_panel_windows=panels,
        are_panels_hidden=set_aside,
    )
    return plan_windows(inputs, over_fullscreen=over_fullscreen)


# ── 떠 있어야 할 창 ─────────────────────────────────────────


def test_nothing_is_visible_before_a_call_in_minimized_mode() -> None:
    windows = _plan(ScreenMode.MINIMIZED, called=False)

    # 창은 미리 만들어 두되 모두 감춥니다(UI-14: 호출 전에는 다른 창을 가리지 않음).
    assert _visible(windows) == {"screen": False, "overlay-0": False, "overlay-1": False}


def test_a_call_shows_the_mark_on_the_primary_monitor_and_veils_on_the_rest() -> None:
    windows = _plan(ScreenMode.MINIMIZED, called=True)

    assert _visible(windows) == {"screen": False, "overlay-0": True, "overlay-1": True}
    kinds = {window.key: window.kind for window in windows}
    assert kinds == {
        "screen": WindowKind.SCREEN,
        "overlay-0": WindowKind.OVERLAY,
        "overlay-1": WindowKind.VEIL,
    }
    rects = {window.key: window.rect for window in windows}
    assert rects == {"screen": _PRIMARY, "overlay-0": _PRIMARY, "overlay-1": _SECOND}


def test_maximized_mode_shows_the_screen_which_draws_its_own_mark() -> None:
    idle = _plan(ScreenMode.MAXIMIZED, called=False)
    called = _plan(ScreenMode.MAXIMIZED, called=True)

    assert _visible(idle) == {"screen": True, "overlay-0": False, "overlay-1": False}
    # 주 모니터의 막과 마크는 프라이데이 화면이 그리므로 그 위에 겹쳐 띄우지 않습니다.
    assert _visible(called) == {"screen": True, "overlay-0": False, "overlay-1": True}


def test_panel_windows_take_the_place_of_the_screen_and_the_mark_stays_up() -> None:
    windows = _plan(ScreenMode.MAXIMIZED, called=False, monitors=(_PRIMARY,), panels=True)

    # 판마다 창 하나, 그리고 프라이데이 화면이 그리던 마크는 주 모니터의 상태 표시 화면이 그립니다(UX-01).
    panel_keys = [f"panel-{panel_id}" for panel_id in PANEL_WINDOW_IDS]
    assert _visible(windows) == {**dict.fromkeys(panel_keys, True), "overlay-0": True}
    kinds = {window.kind for window in windows if window.key in panel_keys}
    assert kinds == {WindowKind.PANEL}


def test_panel_windows_are_hidden_in_minimized_mode() -> None:
    idle = _plan(ScreenMode.MINIMIZED, called=False, monitors=(_PRIMARY,), panels=True)
    called = _plan(ScreenMode.MINIMIZED, called=True, monitors=(_PRIMARY,), panels=True)

    assert not any(_visible(idle).values())
    assert [key for key, shown in _visible(called).items() if shown] == ["overlay-0"]


def test_panels_set_aside_leave_only_the_mark() -> None:
    windows = _plan(
        ScreenMode.MAXIMIZED,
        called=False,
        panels=True,
        set_aside=True,
        secondary=SecondaryView.PANELS,
    )
    visible = _visible(windows)

    # 판의 창과 보조 모니터의 화면은 감추고, 주 모니터의 마크는 그대로 둡니다(UX-01).
    assert all(not visible[panel_key(panel_id)] for panel_id in PANEL_WINDOW_IDS)
    assert visible["side"] is False
    assert visible["overlay-0"] is True


def test_side_panels_get_their_own_windows_on_the_secondary_monitor() -> None:
    windows = _plan(ScreenMode.MAXIMIZED, called=False, panels=True, secondary=SecondaryView.PANELS)
    by_key = {window.key: window for window in windows}
    side_keys = [panel_key(panel_id) for panel_id in SIDE_PANEL_WINDOW_IDS]

    # 보조 모니터의 작업 판과 활동 기록 판은 저마다 작은 창이 되어, 보조 모니터에서 처음 자리를 잽니다.
    assert all(by_key[key].kind is WindowKind.PANEL for key in side_keys)
    assert all(by_key[key].rect == _SECOND for key in side_keys)
    assert all(by_key[key].is_visible for key in side_keys)
    # 주 모니터의 판은 그대로 주 모니터에 둡니다. 보조 모니터의 화면은 조작 중인 창의 표시를 그리려 남깁니다.
    assert all(by_key[panel_key(panel_id)].rect == _PRIMARY for panel_id in PANEL_WINDOW_IDS)
    # 덮는 창에는 조작 중인 창의 표시만 남으므로, 입력을 받지 않는 창으로 띄웁니다.
    side = by_key["side"]
    assert (side.kind, side.rect, side.is_visible) == (WindowKind.SIDE_MARK, _SECOND, True)


def test_the_side_window_takes_no_input_whenever_panels_have_their_own_windows() -> None:
    windows = _plan(
        ScreenMode.MAXIMIZED, called=False, panels=True, secondary=SecondaryView.MARK_ONLY
    )

    # 조작 중인 창의 표시만 고른 때에도 덮는 창은 그리기만 합니다.
    side = next(window for window in windows if window.key == "side")
    assert side.kind is WindowKind.SIDE_MARK


@pytest.mark.parametrize(
    ("secondary", "panels", "monitors"),
    [
        (SecondaryView.MARK_ONLY, True, (_PRIMARY, _SECOND)),
        (SecondaryView.NONE, True, (_PRIMARY, _SECOND)),
        (SecondaryView.PANELS, False, (_PRIMARY, _SECOND)),
        (SecondaryView.PANELS, True, (_PRIMARY,)),
    ],
)
def test_side_panel_windows_appear_only_when_chosen_with_panel_windows_and_a_second_monitor(
    secondary: SecondaryView, panels: bool, monitors: tuple[ScreenRect, ...]
) -> None:
    windows = _plan(
        ScreenMode.MAXIMIZED, called=False, monitors=monitors, panels=panels, secondary=secondary
    )
    keys = {window.key for window in windows}

    assert keys.isdisjoint(panel_key(panel_id) for panel_id in SIDE_PANEL_WINDOW_IDS)


def test_side_panel_windows_are_set_aside_with_the_other_panels() -> None:
    windows = _plan(
        ScreenMode.MAXIMIZED,
        called=False,
        panels=True,
        set_aside=True,
        secondary=SecondaryView.PANELS,
    )
    visible = _visible(windows)

    assert all(not visible[panel_key(panel_id)] for panel_id in SIDE_PANEL_WINDOW_IDS)


def test_setting_aside_does_not_hide_the_single_screen_window() -> None:
    windows = _plan(ScreenMode.MAXIMIZED, called=False, set_aside=True)

    # 프라이데이 화면 하나로 그릴 때는 마크도 그 창이 그리므로 비켜 두지 않습니다.
    assert _visible(windows)["screen"] is True


def test_with_panel_windows_other_monitors_are_veiled_only_while_called() -> None:
    idle = _plan(ScreenMode.MAXIMIZED, called=False, panels=True)
    called = _plan(ScreenMode.MAXIMIZED, called=True, panels=True)

    assert not _visible(idle)["overlay-1"]
    assert _visible(called)["overlay-1"]
    assert "screen" not in _visible(idle)


def test_a_fullscreen_program_holds_the_mark_back_only_in_minimized_mode() -> None:
    held = _plan(ScreenMode.MINIMIZED, called=True, busy=True)
    allowed = _plan(ScreenMode.MINIMIZED, called=True, busy=True, over_fullscreen=True)
    opened = _plan(ScreenMode.MAXIMIZED, called=True, busy=True)

    assert _visible(held) == {"screen": False, "overlay-0": False, "overlay-1": False}
    assert _visible(allowed)["overlay-0"]
    # 최대화 모드는 사용자가 스스로 연 화면입니다.
    assert _visible(opened) == {"screen": True, "overlay-0": False, "overlay-1": True}


@pytest.mark.parametrize("secondary", [SecondaryView.PANELS, SecondaryView.MARK_ONLY])
def test_the_side_screen_covers_the_second_monitor_in_maximized_mode(
    secondary: SecondaryView,
) -> None:
    third = ScreenRect(left=-1920, top=0, width=1920, height=1080)
    monitors = (_PRIMARY, _SECOND, third)

    maximized = _plan(ScreenMode.MAXIMIZED, called=False, monitors=monitors, secondary=secondary)
    minimized = _plan(ScreenMode.MINIMIZED, called=True, monitors=monitors, secondary=secondary)

    # 주 모니터 다음의 모니터 하나에만 두고, 최대화 모드에서만 보입니다(UI-11).
    side = next(window for window in maximized if window.key == "side")
    assert (side.kind, side.rect, side.is_visible) == (WindowKind.SIDE, _SECOND, True)
    assert _visible(minimized)["side"] is False
    # 막은 앞서와 같이 모니터마다 있습니다.
    assert [window.key for window in maximized if window.kind is WindowKind.VEIL] == [
        "overlay-1",
        "overlay-2",
    ]


def test_there_is_no_side_screen_when_none_is_chosen_or_there_is_one_monitor() -> None:
    chosen_none = _plan(ScreenMode.MAXIMIZED, called=False, secondary=SecondaryView.NONE)
    one_monitor = _plan(
        ScreenMode.MAXIMIZED, called=False, monitors=(_PRIMARY,), secondary=SecondaryView.PANELS
    )

    assert "side" not in _visible(chosen_none)
    assert "side" not in _visible(one_monitor)


def test_the_chosen_mark_monitor_comes_first() -> None:
    third = ScreenRect(left=-1920, top=0, width=1920, height=1080)

    assert arrange_monitors((_PRIMARY, _SECOND, third), MarkMonitor.PRIMARY) == (
        _PRIMARY,
        _SECOND,
        third,
    )
    # 모니터 2를 고르면 그 모니터가 맨 앞이고, 주 모니터가 그 다음입니다(UI-12).
    assert arrange_monitors((_PRIMARY, _SECOND, third), MarkMonitor.SECOND) == (
        _SECOND,
        _PRIMARY,
        third,
    )
    # 모니터 3을 고르면 그 모니터가 맨 앞이고, 나머지는 순서 그대로 뒤따릅니다(UX-03).
    assert arrange_monitors((_PRIMARY, _SECOND, third), MarkMonitor.THIRD) == (
        third,
        _PRIMARY,
        _SECOND,
    )
    # 고른 모니터가 꽂혀 있지 않으면 주 모니터에 띄웁니다.
    assert arrange_monitors((_PRIMARY, _SECOND, third), MarkMonitor.FOURTH) == (
        _PRIMARY,
        _SECOND,
        third,
    )
    assert arrange_monitors((_PRIMARY,), MarkMonitor.SECOND) == (_PRIMARY,)
    assert arrange_monitors((), MarkMonitor.SECOND) == ()


def test_no_windows_without_monitors() -> None:
    assert _plan(ScreenMode.MAXIMIZED, called=True, monitors=()) == ()


@pytest.mark.parametrize(
    ("state", "listening", "expected"),
    [
        (VoiceState.IDLE, ListeningState.STANDBY, False),
        (VoiceState.MUTED, ListeningState.MUTED, False),
        (VoiceState.UNAVAILABLE, None, False),
        (VoiceState.LISTENING, ListeningState.LISTENING, True),
        (VoiceState.THINKING, ListeningState.STANDBY, True),
        (VoiceState.SPEAKING, ListeningState.STANDBY, True),
        (VoiceState.WORKING, None, True),
        (VoiceState.APPROVAL, ListeningState.STANDBY, True),
        # 호출어를 막 들었을 때는 백엔드가 알리기 전이라도 창을 띄워 둡니다.
        (VoiceState.IDLE, ListeningState.LISTENING, True),
    ],
)
def test_the_mark_is_shown_only_while_called(
    state: VoiceState, listening: ListeningState | None, expected: bool
) -> None:
    assert is_called(state, listening) is expected


# ── 창을 정해 알리는 쪽 ─────────────────────────────────────


def _view(state: VoiceState, mode: ScreenMode = ScreenMode.MINIMIZED) -> TrayView:
    return TrayView(state=state, is_muted=False, mode=mode)


def _director(
    windows: FakeWindows,
    monitors: FakeMonitors,
    clock: FakeClock,
    *,
    fullscreen: FakeFullscreen | None = None,
    shows_side: bool = True,
) -> DisplayDirector:
    return DisplayDirector(
        windows=windows,
        monitors=monitors,
        fullscreen=fullscreen,
        over_fullscreen=False,
        shows_side=shows_side,
        survey_seconds=1.0,
        hide_delay_seconds=0.5,
        clock=clock,
    )


def test_windows_follow_the_state_and_linger_briefly_after_a_call() -> None:
    windows, clock = FakeWindows(), FakeClock()
    director = _director(windows, FakeMonitors([_PRIMARY]), clock)

    director.start()
    director.update(_view(VoiceState.IDLE), ListeningState.STANDBY)
    assert windows.is_started
    assert _visible(windows.shown[-1]) == {"screen": False, "overlay-0": False}

    # 호출되면 바로 띄웁니다.
    clock.now += 0.2
    director.update(_view(VoiceState.LISTENING), ListeningState.LISTENING)
    assert _visible(windows.shown[-1])["overlay-0"]

    # 호출이 끝난 직후에는 그대로 두고, 조금 지나면 감춥니다.
    clock.now += 0.2
    director.update(_view(VoiceState.IDLE), ListeningState.STANDBY)
    assert _visible(windows.shown[-1])["overlay-0"]
    clock.now += 0.6
    director.update(_view(VoiceState.IDLE), ListeningState.STANDBY)
    assert not _visible(windows.shown[-1])["overlay-0"]


def test_nothing_is_sent_while_nothing_changes_between_surveys() -> None:
    windows, clock = FakeWindows(), FakeClock()
    director = _director(windows, FakeMonitors([_PRIMARY]), clock)

    director.update(_view(VoiceState.IDLE), ListeningState.STANDBY)
    clock.now += 0.2
    director.update(_view(VoiceState.IDLE), ListeningState.STANDBY)
    clock.now += 0.2
    director.update(_view(VoiceState.IDLE), ListeningState.STANDBY)
    assert len(windows.shown) == 1

    # 살필 때가 되면 같아도 다시 알립니다. 창을 띄우는 쪽이 죽었다 살아나도 맞춰집니다.
    clock.now += 1.0
    director.update(_view(VoiceState.IDLE), ListeningState.STANDBY)
    assert len(windows.shown) == 2
    assert windows.shown[0] == windows.shown[1]


def test_a_new_monitor_gets_a_veil_within_a_survey() -> None:
    windows, clock = FakeWindows(), FakeClock()
    monitors = FakeMonitors([_PRIMARY])
    director = _director(windows, monitors, clock)
    director.update(_view(VoiceState.SPEAKING), ListeningState.STANDBY)
    assert list(_visible(windows.shown[-1])) == ["screen", "overlay-0"]

    monitors.value = [_PRIMARY, _SECOND]
    clock.now += 1.0
    director.update(_view(VoiceState.SPEAKING), ListeningState.STANDBY)

    assert _visible(windows.shown[-1]) == {"screen": False, "overlay-0": True, "overlay-1": True}


def test_the_last_monitors_are_kept_when_they_cannot_be_read() -> None:
    windows, clock = FakeWindows(), FakeClock()
    monitors = FakeMonitors([_PRIMARY, _SECOND])
    director = _director(windows, monitors, clock)
    director.update(_view(VoiceState.SPEAKING), ListeningState.STANDBY)

    monitors.is_broken = True
    clock.now += 1.0
    director.update(_view(VoiceState.SPEAKING), ListeningState.STANDBY)
    monitors.is_broken = False
    monitors.value = []
    clock.now += 1.0
    director.update(_view(VoiceState.SPEAKING), ListeningState.STANDBY)

    assert len(windows.shown[-1]) == 3


def test_a_fullscreen_program_hides_the_mark_at_the_next_survey() -> None:
    windows, clock, fullscreen = FakeWindows(), FakeClock(), FakeFullscreen()
    director = _director(windows, FakeMonitors([_PRIMARY]), clock, fullscreen=fullscreen)
    director.update(_view(VoiceState.SPEAKING), ListeningState.STANDBY)
    assert _visible(windows.shown[-1])["overlay-0"]

    fullscreen.value = True
    clock.now += 1.0
    director.update(_view(VoiceState.SPEAKING), ListeningState.STANDBY)

    assert not _visible(windows.shown[-1])["overlay-0"]


def test_the_screen_stays_hidden_until_the_screen_mode_is_known() -> None:
    windows, clock = FakeWindows(), FakeClock()
    director = _director(windows, FakeMonitors([_PRIMARY]), clock)
    maximized = _view(VoiceState.UNAVAILABLE, ScreenMode.MAXIMIZED)

    # 켜진 직후의 "최대화"는 처음의 값일 뿐입니다. 음성 모드로 시작하는 PC에서 화면이 떴다 사라지면 안 됩니다.
    director.update(maximized, None, is_mode_known=False)
    assert _visible(windows.shown[-1]) == {"screen": False, "overlay-0": False}

    # 그 사이에 불러도 막과 마크는 띄웁니다.
    clock.now += 0.2
    director.update(
        _view(VoiceState.IDLE, ScreenMode.MAXIMIZED), ListeningState.LISTENING, is_mode_known=False
    )
    assert _visible(windows.shown[-1]) == {"screen": False, "overlay-0": True}

    clock.now += 0.2
    director.update(
        _view(VoiceState.IDLE, ScreenMode.MAXIMIZED), ListeningState.STANDBY, is_mode_known=True
    )
    assert _visible(windows.shown[-1])["screen"]


def test_the_side_screen_follows_the_chosen_secondary_view() -> None:
    windows = FakeWindows()
    clock = FakeClock()
    director = _director(windows, FakeMonitors([_PRIMARY, _SECOND]), clock)
    view = _view(VoiceState.IDLE, ScreenMode.MAXIMIZED)

    # 백엔드가 알리기 전에는 보조 모니터에 아무것도 띄우지 않습니다.
    director.update(view, None)
    assert "side" not in _visible(windows.shown[-1])

    director.update(view, None, secondary=SecondaryView.PANELS)
    assert _visible(windows.shown[-1])["side"] is True

    # 띄우지 않기로 바꾸면 창을 닫게 목록에서 뺍니다.
    director.update(view, None, secondary=SecondaryView.NONE)
    assert "side" not in _visible(windows.shown[-1])


def test_the_side_screen_is_left_out_when_clicks_cannot_pass_through() -> None:
    windows = FakeWindows()
    director = _director(windows, FakeMonitors([_PRIMARY, _SECOND]), FakeClock(), shows_side=False)

    director.update(
        _view(VoiceState.IDLE, ScreenMode.MAXIMIZED), None, secondary=SecondaryView.PANELS
    )

    assert "side" not in _visible(windows.shown[-1])


def test_the_mark_and_the_screen_move_to_the_chosen_monitor() -> None:
    windows, clock = FakeWindows(), FakeClock()
    director = _director(windows, FakeMonitors([_PRIMARY, _SECOND]), clock)
    maximized = _view(VoiceState.IDLE, ScreenMode.MAXIMIZED)
    director.update(maximized, ListeningState.STANDBY, secondary=SecondaryView.PANELS)
    first = {window.key: window.rect for window in windows.shown[-1]}
    assert (first["screen"], first["side"]) == (_PRIMARY, _SECOND)

    # 다시 띄우지 않고, 다음에 창을 정할 때 바로 따릅니다(UI-12).
    director.set_mark_monitor(MarkMonitor.SECOND)
    director.update(maximized, ListeningState.STANDBY, secondary=SecondaryView.PANELS)

    moved = {window.key: window for window in windows.shown[-1]}
    assert director.mark_monitor is MarkMonitor.SECOND
    assert (moved["screen"].rect, moved["side"].rect) == (_SECOND, _PRIMARY)
    # 마크의 창(overlay-0)도 고른 모니터를 따릅니다.
    assert (moved["overlay-0"].kind, moved["overlay-0"].rect) == (WindowKind.OVERLAY, _SECOND)
    assert (moved["overlay-1"].kind, moved["overlay-1"].rect) == (WindowKind.VEIL, _PRIMARY)


def test_the_mark_stays_on_the_primary_monitor_when_the_chosen_one_is_gone() -> None:
    windows, clock = FakeWindows(), FakeClock()
    monitors = FakeMonitors([_PRIMARY, _SECOND])
    director = _director(windows, monitors, clock)
    director.set_mark_monitor(MarkMonitor.SECOND)
    director.update(_view(VoiceState.SPEAKING), ListeningState.STANDBY)
    assert {window.key: window.rect for window in windows.shown[-1]}["overlay-0"] == _SECOND

    monitors.value = [_PRIMARY]
    clock.now += 1.0
    director.update(_view(VoiceState.SPEAKING), ListeningState.STANDBY)

    assert {window.key: window.rect for window in windows.shown[-1]}["overlay-0"] == _PRIMARY


def test_showing_over_fullscreen_programs_can_be_turned_on_while_running() -> None:
    windows, clock, fullscreen = FakeWindows(), FakeClock(), FakeFullscreen()
    fullscreen.value = True
    director = _director(windows, FakeMonitors([_PRIMARY]), clock, fullscreen=fullscreen)
    director.update(_view(VoiceState.SPEAKING), ListeningState.STANDBY)
    assert not _visible(windows.shown[-1])["overlay-0"]

    director.set_over_fullscreen(True)
    director.update(_view(VoiceState.SPEAKING), ListeningState.STANDBY)

    assert director.over_fullscreen
    assert _visible(windows.shown[-1])["overlay-0"]

    director.set_over_fullscreen(False)
    director.update(_view(VoiceState.SPEAKING), ListeningState.STANDBY)

    assert not _visible(windows.shown[-1])["overlay-0"]


def test_a_changed_capture_choice_is_sent_again_even_when_the_windows_are_the_same() -> None:
    windows, clock = FakeWindows(), FakeClock()
    director = _director(windows, FakeMonitors([_PRIMARY]), clock)
    director.update(_view(VoiceState.SPEAKING), ListeningState.STANDBY)
    director.update(_view(VoiceState.SPEAKING), ListeningState.STANDBY)
    assert len(windows.shown) == 1

    director.set_capture_excluded(False)
    director.update(_view(VoiceState.SPEAKING), ListeningState.STANDBY)

    # 창을 띄우는 쪽이 새 값을 받고, 같은 목록이 한 번 더 갑니다.
    assert windows.capture_excluded == [False]
    assert not director.is_capture_excluded
    assert len(windows.shown) == 2
    assert windows.shown[0] == windows.shown[1]


def test_keeping_panels_on_top_can_be_changed_while_running() -> None:
    windows, clock = FakeWindows(), FakeClock()
    director = _director(windows, FakeMonitors([_PRIMARY]), clock)
    director.update(_view(VoiceState.IDLE, ScreenMode.MAXIMIZED), ListeningState.STANDBY)

    director.set_panels_on_top(False)
    director.update(_view(VoiceState.IDLE, ScreenMode.MAXIMIZED), ListeningState.STANDBY)

    # 창을 띄우는 쪽이 새 값을 받고, 같은 목록이 한 번 더 갑니다.
    assert windows.panels_on_top == [False]
    assert not director.are_panels_on_top
    assert len(windows.shown) == 2


def test_closing_the_director_closes_the_windows() -> None:
    windows = FakeWindows()
    director = _director(windows, FakeMonitors([_PRIMARY]), FakeClock())

    director.close()

    assert windows.is_closed


# ── 창이 여는 주소와 주문 ───────────────────────────────────


def test_each_kind_of_window_opens_its_own_screen_with_its_own_token() -> None:
    addresses = DisplayAddresses(
        web_base_url="http://127.0.0.1:3000/", main_token=_MAIN_TOKEN, overlay_token=_OVERLAY_TOKEN
    )
    base = "http://127.0.0.1:3000/api/screen-session"

    assert (
        addresses.url_of(WindowKind.SCREEN) == f"{base}?screen=main&view=window&token={_MAIN_TOKEN}"
    )
    assert addresses.url_of(WindowKind.OVERLAY) == f"{base}?screen=overlay&token={_OVERLAY_TOKEN}"
    assert (
        addresses.url_of(WindowKind.VEIL)
        == f"{base}?screen=overlay&view=veil&token={_OVERLAY_TOKEN}"
    )
    # 보조 모니터의 화면은 프라이데이 화면의 토큰으로 엽니다.
    assert addresses.url_of(WindowKind.SIDE) == f"{base}?screen=main&view=side&token={_MAIN_TOKEN}"


def test_a_panel_window_opens_the_page_of_its_own_panel() -> None:
    addresses = DisplayAddresses(
        web_base_url="http://127.0.0.1:3000", main_token=_MAIN_TOKEN, overlay_token=_OVERLAY_TOKEN
    )

    url = addresses.url_of(WindowKind.PANEL, "panel-chat")

    assert url == (
        "http://127.0.0.1:3000/api/screen-session?screen=main&view=panel&id=chat"
        f"&token={_MAIN_TOKEN}"
    )


def test_the_side_window_draws_only_the_mark_when_panels_have_their_own_windows() -> None:
    addresses = DisplayAddresses(
        web_base_url="http://127.0.0.1:3000",
        main_token=_MAIN_TOKEN,
        overlay_token=_OVERLAY_TOKEN,
    )
    base = "http://127.0.0.1:3000/api/screen-session"

    # 보조 모니터의 판은 저마다의 창이 그리므로, 보조 모니터의 조작 표시는 조작 중인 창의 표시만 그립니다.
    assert (
        addresses.url_of(WindowKind.SIDE_MARK)
        == f"{base}?screen=main&view=side_mark&token={_MAIN_TOKEN}"
    )
    assert addresses.url_of(WindowKind.PANEL, "panel-side_jobs") == (
        f"{base}?screen=main&view=panel&id=side_jobs&token={_MAIN_TOKEN}"
    )


def test_the_ready_address_carries_no_token() -> None:
    addresses = DisplayAddresses(
        web_base_url="http://127.0.0.1:3000/", main_token=_MAIN_TOKEN, overlay_token=_OVERLAY_TOKEN
    )

    assert addresses.ready_url == "http://127.0.0.1:3000/api/health/live"


def test_addresses_carry_no_token_when_screen_tokens_are_off() -> None:
    addresses = DisplayAddresses(
        web_base_url="http://127.0.0.1:3000", main_token=None, overlay_token=None
    )

    assert addresses.url_of(WindowKind.SCREEN).endswith("?screen=main&view=window")
    assert addresses.url_of(WindowKind.OVERLAY).endswith("?screen=overlay")


def test_an_order_hides_its_address_when_printed() -> None:
    addresses = DisplayAddresses(
        web_base_url="http://127.0.0.1:3000", main_token=_MAIN_TOKEN, overlay_token=_OVERLAY_TOKEN
    )
    window = DisplayWindow(key="screen", kind=WindowKind.SCREEN, rect=_PRIMARY, is_visible=True)

    order = addresses.order_of(window)

    assert (order.left, order.top, order.width, order.height) == (0, 0, 2560, 1440)
    assert order.is_visible
    assert _MAIN_TOKEN in order.url
    assert _MAIN_TOKEN not in repr(order)
    assert _MAIN_TOKEN not in str(DisplayOrders(windows=(order,)))


# ── 창을 주문에 맞추는 쪽 ───────────────────────────────────


class _Backend:
    """한 일을 적어 두는 가짜 창 도구. `broken`에 든 창은 만들 때 실패합니다."""

    def __init__(self, broken: frozenset[str] = frozenset()) -> None:
        self.log: list[str] = []
        self.broken = broken

    def create(self, order: WindowOrder, *, is_capture_excluded: bool) -> None:
        if order.key in self.broken:
            raise RuntimeError("창을 만들지 못함")
        excluded = "excluded" if is_capture_excluded else "captured"
        self.log.append(f"create {order.key} {order.kind.value} {excluded}")

    def place(self, order: WindowOrder) -> None:
        self.log.append(f"place {order.key} {order.left},{order.top} {order.width}x{order.height}")

    def set_visible(self, key: str, is_visible: bool) -> None:
        self.log.append(f"{'show' if is_visible else 'hide'} {key}")

    def set_capture_excluded(self, key: str, is_excluded: bool) -> None:
        self.log.append(f"{'exclude' if is_excluded else 'capture'} {key}")

    def set_panels_on_top(self, is_on_top: bool) -> None:
        self.log.append(f"panels {'top' if is_on_top else 'normal'}")

    def destroy(self, key: str) -> None:
        self.log.append(f"destroy {key}")


def _order(
    key: str,
    *,
    visible: bool,
    kind: WindowKind = WindowKind.OVERLAY,
    rect: ScreenRect = _PRIMARY,
    url: str = "http://127.0.0.1:3000/api/screen-session?screen=overlay",
) -> WindowOrder:
    return WindowOrder(
        key=key,
        kind=kind,
        url=url,
        left=rect.left,
        top=rect.top,
        width=rect.width,
        height=rect.height,
        is_visible=visible,
    )


def _orders(*orders: WindowOrder, is_capture_excluded: bool = True) -> DisplayOrders:
    return DisplayOrders(windows=orders, is_capture_excluded=is_capture_excluded)


def test_windows_are_created_hidden_and_shown_only_when_wanted() -> None:
    backend = _Backend()
    reconciler = WindowReconciler(backend)

    reconciler.apply(_orders(_order("overlay-0", visible=False)))
    assert backend.log == ["create overlay-0 overlay excluded"]

    reconciler.apply(_orders(_order("overlay-0", visible=True)))
    reconciler.apply(_orders(_order("overlay-0", visible=True)))
    reconciler.apply(_orders(_order("overlay-0", visible=False)))

    # 같은 주문이 다시 와도 아무것도 하지 않습니다.
    assert backend.log[1:] == ["show overlay-0", "hide overlay-0"]


def test_a_window_wanted_visible_is_created_then_shown() -> None:
    backend = _Backend()

    WindowReconciler(backend).apply(
        _orders(_order("screen", visible=True, kind=WindowKind.SCREEN), is_capture_excluded=False)
    )

    assert backend.log == ["create screen screen captured", "show screen"]


def test_a_changed_capture_choice_is_put_on_windows_that_are_already_open() -> None:
    backend = _Backend()
    reconciler = WindowReconciler(backend)
    reconciler.apply(_orders(_order("overlay-0", visible=True)))
    backend.log.clear()

    reconciler.apply(_orders(_order("overlay-0", visible=True), is_capture_excluded=False))
    reconciler.apply(_orders(_order("overlay-0", visible=True), is_capture_excluded=False))

    # 창을 다시 만들지 않고 한 번만 입힙니다(UI-12).
    assert backend.log == ["capture overlay-0"]

    # 그 뒤에 새로 만드는 창은 만들 때의 값으로 충분합니다.
    backend.log.clear()
    reconciler.apply(
        _orders(
            _order("overlay-0", visible=True),
            _order("overlay-1", visible=False, rect=_SECOND),
            is_capture_excluded=True,
        )
    )

    assert backend.log == ["exclude overlay-0", "create overlay-1 overlay excluded"]


def test_a_changed_on_top_choice_reaches_the_backend_once() -> None:
    backend = _Backend()
    reconciler = WindowReconciler(backend)
    panel = _order("panel-chat", visible=True, kind=WindowKind.PANEL)
    reconciler.apply(_orders(panel))
    backend.log.clear()

    lowered = DisplayOrders(windows=(panel,), are_panels_on_top=False)
    reconciler.apply(lowered)
    reconciler.apply(lowered)

    assert backend.log == ["panels normal"]


def test_windows_move_when_the_monitors_change_and_close_when_dropped() -> None:
    backend = _Backend()
    reconciler = WindowReconciler(backend)
    reconciler.apply(
        _orders(_order("overlay-0", visible=True), _order("overlay-1", visible=True, rect=_SECOND))
    )
    backend.log.clear()

    smaller = ScreenRect(left=0, top=0, width=1920, height=1080)
    reconciler.apply(_orders(_order("overlay-0", visible=True, rect=smaller)))

    assert backend.log == ["destroy overlay-1", "place overlay-0 0,0 1920x1080"]
    assert reconciler.open_keys == ["overlay-0"]


def test_a_window_is_made_again_when_its_address_changes() -> None:
    backend = _Backend()
    reconciler = WindowReconciler(backend)
    reconciler.apply(_orders(_order("overlay-0", visible=True)))
    backend.log.clear()

    reconciler.apply(_orders(_order("overlay-0", visible=True, url="http://127.0.0.1:3000/new")))

    assert backend.log == [
        "destroy overlay-0",
        "create overlay-0 overlay excluded",
        "show overlay-0",
    ]


def test_one_broken_window_does_not_stop_the_others() -> None:
    backend = _Backend(broken=frozenset({"overlay-0"}))
    reconciler = WindowReconciler(backend)

    reconciler.apply(
        _orders(_order("overlay-0", visible=True), _order("overlay-1", visible=True, rect=_SECOND))
    )

    assert backend.log == ["create overlay-1 overlay excluded", "show overlay-1"]
    assert reconciler.open_keys == ["overlay-1"]

    # 만들지 못한 창은 다음 주문에서 다시 만들어 봅니다.
    backend.broken = frozenset()
    backend.log.clear()
    reconciler.apply(
        _orders(_order("overlay-0", visible=True), _order("overlay-1", visible=True, rect=_SECOND))
    )
    assert backend.log == ["create overlay-0 overlay excluded", "show overlay-0"]


def test_new_windows_wait_until_the_web_server_is_up() -> None:
    backend = _Backend()
    asked: list[str] = []
    is_up = False

    def is_ready(url: str) -> bool:
        asked.append(url)
        return is_up

    reconciler = WindowReconciler(backend, is_ready=is_ready)
    ready_url = "http://127.0.0.1:3000/api/health/live"
    orders = DisplayOrders(windows=(_order("overlay-0", visible=True),), ready_url=ready_url)

    # 웹 서버가 뜨기 전에 열면 오류 화면이 남으므로, 뜰 때까지 만들지 않습니다.
    reconciler.apply(orders)
    reconciler.apply(orders)
    assert backend.log == []
    assert asked == [ready_url, ready_url]

    is_up = True
    reconciler.apply(orders)
    assert backend.log == ["create overlay-0 overlay excluded", "show overlay-0"]

    # 만들 창이 없으면 다시 물어보지 않습니다. 이미 뜬 창은 웹 서버와 상관없이 주문을 따릅니다.
    is_up = False
    reconciler.apply(
        DisplayOrders(windows=(_order("overlay-0", visible=False),), ready_url=ready_url)
    )
    assert backend.log[-1] == "hide overlay-0"
    assert len(asked) == 3


def test_orders_are_served_line_by_line_and_windows_close_when_the_input_ends() -> None:
    backend = _Backend()
    reconciler = WindowReconciler(backend)
    first = _orders(_order("overlay-0", visible=True)).model_dump_json()
    unknown_field = json.dumps({"windows": [], "is_capture_excluded": True, "extra": 1})

    serve([first + "\n", "\n", "not json\n", unknown_field + "\n"], reconciler)

    # 알아볼 수 없는 줄은 버리고, 줄이 끊기면 창을 모두 닫습니다.
    assert backend.log == [
        "create overlay-0 overlay excluded",
        "show overlay-0",
        "destroy overlay-0",
    ]
    assert reconciler.open_keys == []


# ── Windows에서만 쓰는 것 ───────────────────────────────────


@pytest.mark.skipif(sys.platform == "win32", reason="Windows가 아닌 곳에서만 봅니다")
def test_there_are_no_windows_outside_windows() -> None:
    assert build_window_host("FRIDAY") is None
    assert build_fullscreen_probe() is None


@pytest.mark.parametrize(
    ("state", "expected"),
    [(1, False), (2, True), (3, True), (4, True), (5, False), (6, False), (7, False)],
)
def test_only_fullscreen_states_count_as_busy(state: int, expected: bool) -> None:
    assert is_busy_state(state) is expected


def test_a_covering_topmost_window_is_busy_only_if_the_front_window_is_fullscreen() -> None:
    # Windows는 프라이데이의 막처럼 늘 위에 있는 창이 모니터를 덮어도 2를 알립니다.
    assert is_busy_state(2, is_foreground_fullscreen=False) is False
    assert is_busy_state(2, is_foreground_fullscreen=True) is True
    # Direct3D 전체 화면과 발표 모드는 맨 앞의 창과 상관없이 바쁨입니다.
    assert is_busy_state(3, is_foreground_fullscreen=False) is True
    assert is_busy_state(4, is_foreground_fullscreen=False) is True


_MONITOR = (0, 0, 3840, 2160)


@pytest.mark.parametrize(
    ("class_name", "window", "expected"),
    [
        ("GameWindow", (0, 0, 3840, 2160), True),
        ("GameWindow", (-8, -8, 3848, 2168), True),
        # 최대화한 창은 작업 표시줄을 비워 둡니다.
        ("Chrome_WidgetWin_1", (-8, -8, 3848, 2088), False),
        (DISPLAY_WINDOW_CLASS, (0, 0, 3840, 2160), False),
        ("WorkerW", (0, 0, 3840, 2160), False),
        ("Progman", (0, 0, 3840, 2160), False),
    ],
)
def test_only_another_program_covering_its_monitor_counts_as_fullscreen(
    class_name: str, window: tuple[int, int, int, int], expected: bool
) -> None:
    assert is_fullscreen_window(class_name, window, _MONITOR) is expected


def _blocks(director: DisplayDirector) -> bool:
    """스스로 여는 화면을 지금 막는지. 함수로 읽어, 타입 검사기가 앞선 확인의 값으로 좁혀 보지 않게 합니다."""
    return director.blocks_automatic_screen()


def test_a_screen_opened_without_being_asked_is_held_back_by_a_fullscreen_program() -> None:
    fullscreen = FakeFullscreen()
    director = _director(
        FakeWindows(), FakeMonitors([_PRIMARY]), FakeClock(), fullscreen=fullscreen
    )

    # 살필 때를 기다리지 않고 그때그때 다시 읽습니다(UI-12).
    assert not _blocks(director)
    fullscreen.value = True
    assert _blocks(director)

    # 그 위에도 띄우기로 했으면 막지 않습니다.
    director.set_over_fullscreen(True)
    assert not _blocks(director)


def test_a_pc_that_cannot_see_fullscreen_programs_never_holds_the_screen_back() -> None:
    director = _director(FakeWindows(), FakeMonitors([_PRIMARY]), FakeClock())

    assert not _blocks(director)
