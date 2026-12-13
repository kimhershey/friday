"""
@file test_webview2_windows.py
@description 표시 창 관리(HST-STAT-04) — WebView2를 직접 합성하는 창의 성질, 마우스 입력, 화면이 보낸 메시지를 읽는 계산을 확인합니다.
@module agent.tests.test_webview2_windows

창과 WebView2를 실제로 띄우는 일은 Windows의 화면이 있어야 해서 여기서 보지 않습니다.
"""

import json

import pytest

from agent.status.ports import WindowKind
from agent.status.solid_regions import parse_solid_report
from agent.status.webview2_windows import (
    WM_LBUTTONDOWN,
    WM_MOUSEHWHEEL,
    WM_MOUSELEAVE,
    WM_MOUSEMOVE,
    WM_MOUSEWHEEL,
    WM_XBUTTONUP,
    WS_EX_LAYERED,
    WS_EX_NOACTIVATE,
    WS_EX_NOREDIRECTIONBITMAP,
    WS_EX_TOOLWINDOW,
    WS_EX_TOPMOST,
    WS_EX_TRANSPARENT,
    mouse_input_of,
    origin_of,
    read_solid_message,
    window_style,
)

_ORIGIN = "http://127.0.0.1:3000"


def _lparam(x: int, y: int) -> int:
    return ((y & 0xFFFF) << 16) | (x & 0xFFFF)


# ── 창의 성질 ─────────────────────────────────────────────


@pytest.mark.parametrize("kind", list(WindowKind))
@pytest.mark.parametrize("passes_clicks", [True, False])
def test_every_window_leaves_its_background_to_the_web(
    kind: WindowKind, passes_clicks: bool
) -> None:
    # 창이 바탕을 그리지 않아야 웹의 반투명이 다른 프로그램 위에 비칩니다.
    assert window_style(kind, passes_clicks=passes_clicks).ex_style & WS_EX_NOREDIRECTIONBITMAP


@pytest.mark.parametrize("kind", [WindowKind.OVERLAY, WindowKind.VEIL])
def test_veil_and_mark_never_take_input_or_focus(kind: WindowKind) -> None:
    style = window_style(kind, passes_clicks=True)

    assert not style.takes_input
    assert style.stays_on_top
    assert not style.is_gated
    wanted = WS_EX_LAYERED | WS_EX_TRANSPARENT | WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW | WS_EX_TOPMOST
    assert style.ex_style & wanted == wanted


@pytest.mark.parametrize("kind", [WindowKind.SCREEN, WindowKind.SIDE])
def test_the_screen_passes_clicks_outside_its_panels_and_stays_on_top(kind: WindowKind) -> None:
    style = window_style(kind, passes_clicks=True)

    assert style.takes_input
    assert style.is_gated
    assert style.stays_on_top
    # 클릭을 넘기려면 겹쳐 그리는 창이어야 하고, 처음에는 입력을 받는 채로 시작합니다.
    assert style.ex_style & WS_EX_LAYERED
    assert not style.ex_style & WS_EX_TRANSPARENT
    assert not style.ex_style & WS_EX_NOACTIVATE


def test_without_click_through_the_screen_is_an_ordinary_window() -> None:
    style = window_style(WindowKind.SCREEN, passes_clicks=False)

    assert style.takes_input
    assert not style.is_gated
    assert not style.stays_on_top
    assert style.ex_style == WS_EX_NOREDIRECTIONBITMAP


# ── 마우스 입력 ───────────────────────────────────────────


def test_a_click_keeps_its_place_and_keys() -> None:
    mouse = mouse_input_of(WM_LBUTTONDOWN, 0x0001, _lparam(120, 45))

    assert mouse is not None
    assert (mouse.kind, mouse.virtual_keys, mouse.mouse_data) == (WM_LBUTTONDOWN, 1, 0)
    assert (mouse.x, mouse.y, mouse.is_screen_point) == (120, 45, False)


def test_a_place_left_of_or_above_the_window_stays_negative() -> None:
    # 마우스를 잡아 둔 채 창 밖으로 끌면 자리가 음수로 옵니다.
    mouse = mouse_input_of(WM_MOUSEMOVE, 0, _lparam(-5, -30))

    assert mouse is not None
    assert (mouse.x, mouse.y) == (-5, -30)


@pytest.mark.parametrize(("message", "delta"), [(WM_MOUSEWHEEL, -120), (WM_MOUSEHWHEEL, 240)])
def test_a_wheel_carries_its_signed_amount_and_a_screen_place(message: int, delta: int) -> None:
    wparam = ((delta & 0xFFFF) << 16) | 0x0008  # Ctrl을 누른 채
    mouse = mouse_input_of(message, wparam, _lparam(-1000, 900))

    assert mouse is not None
    assert mouse.mouse_data == delta & 0xFFFFFFFF
    assert mouse.virtual_keys == 0x0008
    # 휠의 자리는 화면 전체에서 잰 값이라 창 안의 자리로 바꿔야 합니다(왼쪽 모니터는 음수).
    assert (mouse.x, mouse.y, mouse.is_screen_point) == (-1000, 900, True)


def test_an_x_button_says_which_one() -> None:
    mouse = mouse_input_of(WM_XBUTTONUP, (2 << 16), _lparam(1, 2))

    assert mouse is not None
    assert mouse.mouse_data == 2


def test_leaving_the_window_has_no_place() -> None:
    mouse = mouse_input_of(WM_MOUSELEAVE, 123, 456)

    assert mouse is not None
    assert (mouse.kind, mouse.virtual_keys, mouse.mouse_data, mouse.x, mouse.y) == (
        WM_MOUSELEAVE,
        0,
        0,
        0,
        0,
    )


@pytest.mark.parametrize("message", [0x0100, 0x0007, 0x0020, 0x01FF, 0x020F])
def test_other_messages_are_not_mouse_input(message: int) -> None:
    assert mouse_input_of(message, 0, 0) is None


# ── 화면이 보낸 메시지 ─────────────────────────────────────


def _solid(payload: object) -> str:
    return json.dumps({"kind": "solid_regions", "payload": payload})


def test_the_screen_reports_where_it_takes_input() -> None:
    report = {"scale": 1.5, "rects": [[10, 20, 100, 50]]}

    payload = read_solid_message(f"{_ORIGIN}/?view=window", _ORIGIN, _solid(report))

    assert payload == report
    assert parse_solid_report(payload) is not None


@pytest.mark.parametrize(
    "source",
    [
        "http://evil.example/",
        "http://127.0.0.1:3001/",
        "https://127.0.0.1:3000/",
        "file:///C:/page.html",
        "about:blank",
    ],
)
def test_a_report_from_another_origin_is_ignored(source: str) -> None:
    assert read_solid_message(source, _ORIGIN, _solid({"scale": 1, "rects": []})) is None


@pytest.mark.parametrize(
    "message",
    ["not json", "[]", json.dumps({"kind": "other", "payload": {}}), json.dumps("solid_regions")],
)
def test_other_messages_are_ignored(message: str) -> None:
    assert read_solid_message(f"{_ORIGIN}/", _ORIGIN, message) is None


def test_a_window_without_a_web_origin_takes_no_report() -> None:
    assert read_solid_message(f"{_ORIGIN}/", None, _solid({"scale": 1, "rects": []})) is None


def test_the_origin_ignores_path_query_and_case() -> None:
    assert origin_of("HTTP://127.0.0.1:3000/api/screen-session?token=x") == _ORIGIN
    assert origin_of("about:blank") is None
