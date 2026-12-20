"""
@file webview2_windows.py
@description 표시 창 관리(HST-STAT-04) — Windows에서 WebView2를 DirectComposition으로 직접 합성해 프라이데이 화면과 상태 표시 화면을 띄웁니다.
@module agent.status.webview2_windows

Windows에서만 씁니다. 다른 운영체제에서는 이 모듈에 구현이 없습니다(`build_window_host`가 None을 내줌).

왜 직접 합성하는가: 창 안에 WebView2를 넣는 방식(pywebview, WinForms)은 웹의 투명한 자리에 창의 바탕색이 비쳐
화면이 하얗게 덮입니다. WebView2가 그린 것은 창의 겹쳐 그리기(layered, colorkey)가 닿지 않는 따로 된 층이기
때문입니다. 그래서 창은 바탕을 그리지 않는 창(WS_EX_NOREDIRECTIONBITMAP)으로 만들고, WebView2의 화면을
DirectComposition의 층으로 그 창에 직접 붙입니다. 그러면 웹이 그린 반투명이 그대로 다른 프로그램 위에 비칩니다.

- 프라이데이 화면(EU-13): 판, 기능 창, 단추가 놓인 자리에서만 입력을 받고, 그 밖의 클릭은 아래 창으로 넘깁니다(UI-15).
  아래 창을 눌러도 판이 가려지지 않게 늘 위에 둡니다. 이 기능을 끄면 창 전체가 입력을 받고 늘 위에 두지 않습니다.
- 상태 표시 화면(EU-15): 늘 위에 있고, 클릭과 키 입력을 아래 창으로 넘기고, 포커스를 가져가지 않고,
  작업 표시줄에 나오지 않고, 화면 캡처에 찍히지 않습니다(UI-10).
- 보조 모니터의 조작 표시: 판마다 창을 따로 띄울 때 보조 모니터를 덮는 창. 조작 중인 창의 표시만 그리고,
  상태 표시 화면처럼 클릭과 키 입력을 늘 아래 창으로 넘깁니다. 보조 모니터의 판은 판의 창으로 따로 띄웁니다.
- 판의 창(UX-01~03): 판이나 기능 창 하나를 그리는 작은 창. 화면(웹)이 알린 내용의 크기를 따르고, 제목 줄을
  끌면 다른 모니터까지 옮겨집니다. 내용이 없으면 감춥니다. 자리와 크기의 계산은 `panel_layout`에 있습니다.
- 창의 자리는 실제 화소로 직접 정합니다. 배율이 다른 모니터가 섞여도 호스트 에이전트가 읽은 자리와 맞습니다.
- 마우스는 창이 받아 WebView2에 넘기고(SendMouseInput), 키보드는 창이 포커스를 받을 때 WebView2로 넘깁니다.
- 웹이 입력을 받는 자리를 알리는 함수는 예전과 같은 이름(`window.pywebview.api.set_solid_regions`)으로
  페이지가 열리기 전에 넣어 두므로, 웹은 무엇이 창을 띄웠는지 몰라도 됩니다. 판의 창이 쓰는 함수
  (`set_window_frame`, `set_drag_regions`, `nudge_window`)도 같은 곳에 둡니다. 창을 옮긴 자리는
  `fridayhost` 사건으로 웹에 알려, 웹이 기억하게 합니다(UI-17).
- 창과 WebView2는 주 스레드에서만 다룹니다. 창을 맞추는 스레드는 할 일을 주 스레드에 넘기고 끝나기를 기다립니다.

WebView2의 .NET 어셈블리와 로더, 그리고 .NET을 부르는 pythonnet은 pywebview 패키지에 든 것을 씁니다.
"""

import json
import sys
import time
from dataclasses import dataclass, field, replace
from urllib.parse import urlsplit

from agent.status.panel_layout import PanelFrame
from agent.status.ports import WindowKind
from agent.status.window_backend import DISPLAY_WINDOW_CLASS, WindowHost

# ── 창의 성질(운영체제와 상관없는 계산) ─────────────────────────────

WS_EX_TOPMOST = 0x00000008
WS_EX_TRANSPARENT = 0x00000020
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_LAYERED = 0x00080000
WS_EX_NOREDIRECTIONBITMAP = 0x00200000
WS_EX_NOACTIVATE = 0x08000000


def takes_input(kind: WindowKind) -> bool:
    """입력을 받는 창인지. 프라이데이 화면, 보조 모니터의 화면, 판의 창이 받습니다. 보조 모니터의 조작 표시는 받지 않습니다."""
    return kind in (WindowKind.SCREEN, WindowKind.SIDE, WindowKind.PANEL)


@dataclass(frozen=True)
class WindowStyle:
    """
    창의 종류에 따라 정해지는 창의 성질.

    @param ex_style: 창을 만들 때 주는 확장 성질
    @param is_gated: 판 밖의 클릭을 아래 창으로 넘기는 창인지(마우스의 자리에 따라 클릭 통과를 켜고 끔)
    @param stays_on_top: 늘 위에 두는 창인지
    @param takes_input: 입력을 받는 창인지
    """

    ex_style: int
    is_gated: bool
    stays_on_top: bool
    takes_input: bool


def window_style(
    kind: WindowKind, *, passes_clicks: bool, panels_on_top: bool = True
) -> WindowStyle:
    """
    창의 종류에 맞는 성질을 정합니다.

    모든 창은 바탕을 그리지 않습니다(WS_EX_NOREDIRECTIONBITMAP). 그래야 WebView2가 그린 반투명이 그대로 비칩니다.
    클릭을 아래 창으로 넘기려면 겹쳐 그리는 창(WS_EX_LAYERED)이어야 합니다. 겹쳐 그리는 창이어도
    DirectComposition으로 붙인 층은 반투명이 그대로 그려집니다.

    @param kind: 창의 종류
    @param passes_clicks: 프라이데이 화면에서 판 밖의 클릭을 아래 창으로 넘길지(UI-15)
    @param panels_on_top: 판의 창을 늘 다른 창 위에 둘지(UX-01)
    @returns: 창의 성질
    """
    if kind is WindowKind.PANEL:
        # 판의 창: 창 전체가 판이라 클릭을 넘길 자리가 없습니다. 작업 표시줄에는 나오지 않습니다(트레이로 다룸).
        ex_style = WS_EX_NOREDIRECTIONBITMAP | WS_EX_TOOLWINDOW
        if panels_on_top:
            ex_style |= WS_EX_TOPMOST
        return WindowStyle(
            ex_style=ex_style, is_gated=False, stays_on_top=panels_on_top, takes_input=True
        )
    accepts = takes_input(kind)
    is_gated = accepts and passes_clicks
    stays_on_top = not accepts or is_gated
    ex_style = WS_EX_NOREDIRECTIONBITMAP
    if not accepts:
        # 막과 마크: 늘 클릭과 키 입력을 넘기고, 포커스를 가져가지 않고, 작업 표시줄에 나오지 않습니다.
        ex_style |= WS_EX_LAYERED | WS_EX_TRANSPARENT | WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW
    elif is_gated:
        # 입력을 받는 채로 시작하고, 마우스가 판 밖에 있을 때만 WS_EX_TRANSPARENT를 붙입니다.
        ex_style |= WS_EX_LAYERED
    if stays_on_top:
        ex_style |= WS_EX_TOPMOST
    return WindowStyle(
        ex_style=ex_style, is_gated=is_gated, stays_on_top=stays_on_top, takes_input=accepts
    )


# ── 마우스 메시지를 WebView2의 입력으로(운영체제와 상관없는 계산) ─────

WM_MOUSEMOVE = 0x0200
WM_LBUTTONDOWN = 0x0201
WM_LBUTTONUP = 0x0202
WM_RBUTTONDOWN = 0x0204
WM_RBUTTONUP = 0x0205
WM_MBUTTONDOWN = 0x0207
WM_MBUTTONUP = 0x0208
WM_MOUSEWHEEL = 0x020A
WM_XBUTTONDOWN = 0x020B
WM_XBUTTONUP = 0x020C
WM_XBUTTONDBLCLK = 0x020D
WM_MOUSEHWHEEL = 0x020E
WM_MOUSELEAVE = 0x02A3

# WebView2에 넘기는 마우스 메시지. CoreWebView2MouseEventKind의 값은 Windows의 메시지 번호와 같습니다.
FORWARDED_MOUSE_MESSAGES = frozenset(range(WM_MOUSEMOVE, WM_MOUSEHWHEEL + 1)) | {WM_MOUSELEAVE}
BUTTON_DOWN_MESSAGES = frozenset({WM_LBUTTONDOWN, WM_RBUTTONDOWN, WM_MBUTTONDOWN, WM_XBUTTONDOWN})
BUTTON_UP_MESSAGES = frozenset({WM_LBUTTONUP, WM_RBUTTONUP, WM_MBUTTONUP, WM_XBUTTONUP})
# 자리가 창이 아니라 화면 전체에서 잰 값으로 오는 메시지.
_SCREEN_POINT_MESSAGES = frozenset({WM_MOUSEWHEEL, WM_MOUSEHWHEEL})
_XBUTTON_MESSAGES = frozenset({WM_XBUTTONDOWN, WM_XBUTTONUP, WM_XBUTTONDBLCLK})


@dataclass(frozen=True)
class MouseInput:
    """
    WebView2에 넘길 마우스 입력 하나.

    @param kind: 입력의 종류(Windows의 메시지 번호)
    @param virtual_keys: 눌려 있는 단추와 키(wParam의 아래 16비트)
    @param mouse_data: 휠이 구른 양(부호 있는 값을 32비트로) 또는 X 단추의 번호. 그 밖에는 0
    @param x: 가로 자리
    @param y: 세로 자리
    @param is_screen_point: 자리가 화면 전체에서 잰 값이라 창 안의 자리로 바꿔야 하는지
    """

    kind: int
    virtual_keys: int
    mouse_data: int
    x: int
    y: int
    is_screen_point: bool


def _signed_word(value: int) -> int:
    """16비트 값을 부호 있는 수로 읽습니다."""
    value &= 0xFFFF
    return value - 0x10000 if value & 0x8000 else value


def mouse_input_of(message: int, wparam: int, lparam: int) -> MouseInput | None:
    """
    창이 받은 마우스 메시지를 WebView2에 넘길 입력으로 바꿉니다.

    @param message: 메시지 번호
    @param wparam: 메시지의 wParam
    @param lparam: 메시지의 lParam(자리)
    @returns: 넘길 입력. 넘기지 않는 메시지면 None
    """
    if message not in FORWARDED_MOUSE_MESSAGES:
        return None
    if message == WM_MOUSELEAVE:
        return MouseInput(WM_MOUSELEAVE, 0, 0, 0, 0, is_screen_point=False)
    mouse_data = 0
    high_word = (wparam >> 16) & 0xFFFF
    if message in _SCREEN_POINT_MESSAGES:
        mouse_data = _signed_word(high_word) & 0xFFFFFFFF
    elif message in _XBUTTON_MESSAGES:
        mouse_data = high_word
    return MouseInput(
        kind=message,
        virtual_keys=wparam & 0xFFFF,
        mouse_data=mouse_data,
        x=_signed_word(lparam),
        y=_signed_word(lparam >> 16),
        is_screen_point=message in _SCREEN_POINT_MESSAGES,
    )


# ── 웹과 주고받기(운영체제와 상관없는 계산) ───────────────────────────

# 웹이 입력을 받는 자리를 알리는 함수를 페이지가 열리기 전에 넣어 둡니다. 웹은 예전(pywebview)과 같은 이름으로 찾습니다.
BRIDGE_SCRIPT = """
(() => {
  const host = window.chrome && window.chrome.webview;
  if (!host || window.pywebview) {
    return;
  }
  const send = (kind) => (payload) => {
    host.postMessage({ kind, payload });
    return true;
  };
  const api = Object.freeze({
    set_solid_regions: send("solid_regions"),
    set_window_frame: send("window_frame"),
    set_drag_regions: send("drag_regions"),
    nudge_window: send("nudge_window"),
  });
  Object.defineProperty(window, "pywebview", { value: Object.freeze({ api }) });
  host.addEventListener("message", (event) => {
    window.dispatchEvent(new CustomEvent("fridayhost", { detail: event.data }));
  });
  const ready = () => window.dispatchEvent(new Event("pywebviewready"));
  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", ready, { once: true });
  } else {
    ready();
  }
})();
"""
_SOLID_REGIONS_KIND = "solid_regions"
WINDOW_FRAME_KIND = "window_frame"
DRAG_REGIONS_KIND = "drag_regions"
NUDGE_WINDOW_KIND = "nudge_window"
_WEB_MESSAGE_KINDS = frozenset(
    {_SOLID_REGIONS_KIND, WINDOW_FRAME_KIND, DRAG_REGIONS_KIND, NUDGE_WINDOW_KIND}
)
# 창을 옮긴 자리를 웹에 알리는 메시지의 종류. 웹(common/lib/hostWindow)과 같습니다.
_MOVED_KIND = "window_moved"
# 끌어 옮긴 자리를 웹이 받아 적기 전에 온 보고가 창을 되돌리지 않게, 이 시간 동안은 옮긴 자리를 앞세웁니다(초).
PENDING_PLACE_SECONDS = 3.0
# 화살표 키로 한 번에 옮길 수 있는 거리의 한도(CSS 화소).
_MAX_NUDGE = 200


def origin_of(url: str) -> str | None:
    """
    주소의 출처(scheme://host:port)를 읽습니다.

    @param url: 주소
    @returns: 출처. http나 https가 아니면 None
    """
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.netloc:
        return None
    return f"{parts.scheme}://{parts.netloc}".lower()


def read_web_message(
    source: str, expected_origin: str | None, message_json: str
) -> tuple[str, object] | None:
    """
    웹이 보낸 메시지의 종류와 내용을 꺼냅니다.

    @param source: 메시지를 보낸 문서의 주소
    @param expected_origin: 창이 연 주소의 출처. 다른 출처에서 온 메시지는 버립니다.
    @param message_json: 메시지(JSON)
    @returns: 종류와 내용. 받아들일 수 없으면 None
    """
    if expected_origin is None or origin_of(source) != expected_origin:
        return None
    try:
        message = json.loads(message_json)
    except ValueError:
        return None
    if not isinstance(message, dict):
        return None
    kind = message.get("kind")
    if not isinstance(kind, str) or kind not in _WEB_MESSAGE_KINDS:
        return None
    return kind, message.get("payload")


def read_solid_message(source: str, expected_origin: str | None, message_json: str) -> object:
    """
    웹이 보낸 메시지에서 입력을 받는 자리의 보고를 꺼냅니다.

    @param source: 메시지를 보낸 문서의 주소
    @param expected_origin: 창이 연 주소의 출처. 다른 출처에서 온 메시지는 버립니다.
    @param message_json: 메시지(JSON)
    @returns: 보고(`parse_solid_report`에 넘길 값). 받아들일 수 없으면 None
    """
    message = read_web_message(source, expected_origin, message_json)
    if message is None or message[0] != _SOLID_REGIONS_KIND:
        return None
    return message[1]


def moved_message(name: str, x: int, y: int) -> str:
    """
    창을 옮긴 자리를 웹에 알리는 메시지를 만듭니다. 웹이 받아 기억합니다(UI-17).

    @param name: 자리를 기억하는 이름
    @param x: 창의 왼쪽 끝(실제 화소, 모든 모니터를 잇는 좌표)
    @param y: 창의 위쪽 끝
    @returns: 메시지(JSON)
    """
    return json.dumps({"kind": _MOVED_KIND, "name": name, "x": x, "y": y})


def read_nudge(payload: object) -> tuple[int, int] | None:
    """
    화살표 키로 창을 옮겨 달라는 요청을 읽습니다.

    @param payload: `{"dx": 가로로 옮길 거리, "dy": 세로로 옮길 거리}` (CSS 화소)
    @returns: 옮길 거리. 모양이 다르거나 너무 크면 None
    """
    if not isinstance(payload, dict):
        return None
    distances: list[int] = []
    for name in ("dx", "dy"):
        value = payload.get(name, 0)
        if isinstance(value, bool) or not isinstance(value, int | float) or abs(value) > _MAX_NUDGE:
            return None
        distances.append(round(value))
    return (distances[0], distances[1])


class PendingPlaces:
    """
    끌어 옮긴 자리를 웹이 받아 적을 때까지 잠깐 쥐고 있는 곳.

    웹은 크기를 알릴 때마다 기억해 둔 자리도 함께 알립니다. 방금 끌어 옮긴 자리를 웹이 아직 받아 적지 못했으면
    그 보고에는 옛 자리가 실려 오므로, 그동안은 옮긴 자리를 앞세웁니다.
    """

    def __init__(self, *, lifetime_seconds: float = PENDING_PLACE_SECONDS) -> None:
        """
        @param lifetime_seconds: 옮긴 자리를 앞세우는 시간. 웹이 끝내 받아 적지 못해도 이 뒤에는 웹의 보고를 따릅니다.
        """
        self._lifetime_seconds = lifetime_seconds
        self._places: dict[str, tuple[tuple[int, int], float]] = {}

    def hold(self, name: str, place: tuple[int, int], now: float | None = None) -> None:
        """방금 옮긴 자리를 쥡니다."""
        started = time.monotonic() if now is None else now
        self._places[name] = (place, started)

    def settle(self, frame: PanelFrame, now: float | None = None) -> PanelFrame:
        """
        웹의 보고에 쥐고 있는 자리를 입힙니다.

        @param frame: 웹이 알린 것
        @param now: 지금의 시각(시험에서 정해 줌)
        @returns: 쥐고 있는 자리가 있으면 그 자리로 바꾼 보고, 아니면 그대로
        """
        held = self._places.get(frame.name)
        if held is None:
            return frame
        place, started = held
        current = time.monotonic() if now is None else now
        # 웹이 같은 자리를 알려 왔거나(받아 적음) 시간이 지났으면 놓습니다.
        if frame.place == place or current - started > self._lifetime_seconds:
            del self._places[frame.name]
            return frame
        return replace(frame, place=place)


def build_window_host(title: str, *, passes_clicks: bool = True) -> WindowHost | None:
    """
    이 운영체제에서 창을 그리는 도구를 만듭니다.

    @param title: 창의 제목. 화면을 찍을 때 프라이데이의 창을 알아보는 데 씁니다.
    @param passes_clicks: 프라이데이 화면에서 판 밖의 클릭을 아래 창으로 넘길지(UI-15)
    @returns: Windows면 구현, 그 밖이면 None(창을 띄우지 않음)
    """
    # 운영체제를 가르는 갈래는 둘 다 적어야 타입 검사가 양쪽 운영체제에서 통과합니다.
    if sys.platform == "win32":
        return CompositionWindowHost(title, passes_clicks=passes_clicks)
    else:
        return None


if sys.platform == "win32":
    import ctypes
    import logging
    import os
    import shutil
    import tempfile
    import threading
    import time
    import uuid
    from collections import deque
    from collections.abc import Callable
    from ctypes import wintypes
    from pathlib import Path
    from typing import Any

    import webview

    from agent.status.display_messages import WindowOrder
    from agent.status.panel_layout import (
        DragRegions,
        MonitorArea,
        PanelSpot,
        panel_size,
        parse_drag_regions,
        parse_panel_frame,
        place_panels,
    )
    from agent.status.solid_regions import GateBoard, InputGate, parse_solid_report
    from agent.status.window_backend import WindowBackend
    from shared.protocol.host_control import ScreenRect

    logger = logging.getLogger(__name__)

    # 마우스의 자리를 살피는 간격(초). 판 위로 올라온 뒤 이 안에 입력을 받기 시작합니다.
    _CURSOR_WATCH_SECONDS = 0.03
    # WebView2의 준비(환경, 창 붙이기, 스크립트 넣기)를 기다리는 시간(초).
    _CREATE_WAIT_SECONDS = 30.0
    # 마우스 단추의 가상 키: 왼쪽, 오른쪽, 가운데.
    _MOUSE_BUTTON_KEYS = (0x01, 0x02, 0x04)
    _KEY_IS_DOWN = 0x8000

    _WINDOW_CLASS = DISPLAY_WINDOW_CLASS
    _WS_POPUP = 0x80000000
    _GWL_EXSTYLE = -20
    _LWA_ALPHA = 0x00000002
    _OPAQUE = 255
    _HWND_TOP = 0
    _HWND_TOPMOST = -1
    _HWND_NOTOPMOST = -2
    _SWP_NOSIZE = 0x0001
    _SWP_NOMOVE = 0x0002
    _SWP_NOZORDER = 0x0004
    _SWP_NOACTIVATE = 0x0010
    _DEFAULT_DPI = 96
    # 두 배율을 같다고 보는 차이.
    _SCALE_TOLERANCE = 0.001
    _MDT_EFFECTIVE_DPI = 0
    _MONITOR_DEFAULTTONULL = 0
    _MONITOR_DEFAULTTONEAREST = 2
    # 판의 창을 만들 때의 크기(실제 화소). 화면(웹)이 내용의 크기를 알리면 바로 그 크기로 바꿉니다.
    _PANEL_INITIAL_SIZE = (640, 480)
    _SW_HIDE = 0
    _SW_SHOW = 5
    _SW_SHOWNOACTIVATE = 4
    _WDA_NONE = 0x00000000
    _WDA_EXCLUDEFROMCAPTURE = 0x00000011
    _DPI_AWARENESS_PER_MONITOR_V2 = -4
    _HTCLIENT = 1
    _TME_LEAVE = 0x00000002
    _IDC_ARROW = 32512

    _WM_DESTROY = 0x0002
    _WM_SETFOCUS = 0x0007
    _WM_CLOSE = 0x0010
    _WM_QUIT = 0x0012
    _WM_SETCURSOR = 0x0020
    _WM_CAPTURECHANGED = 0x0215
    _WM_DPICHANGED = 0x02E0
    _WM_APP_CALL = 0x8000 + 1
    _PM_REMOVE = 0x0001

    # DirectComposition(dcomp.h)의 인터페이스 번호와 vtable 자리.
    _IID_IDCOMPOSITION_DEVICE = "C37EA93A-E7AA-450D-B16F-9746CB0407F3"
    _VT_RELEASE = 2
    _VT_DEVICE_COMMIT = 3
    _VT_DEVICE_CREATE_TARGET_FOR_HWND = 6
    _VT_DEVICE_CREATE_VISUAL = 7
    _VT_TARGET_SET_ROOT = 3

    _LRESULT = ctypes.c_ssize_t
    _WNDPROC = ctypes.WINFUNCTYPE(
        _LRESULT, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM
    )

    class _WNDCLASSEXW(ctypes.Structure):
        _fields_ = [
            ("cbSize", wintypes.UINT),
            ("style", wintypes.UINT),
            ("lpfnWndProc", _WNDPROC),
            ("cbClsExtra", ctypes.c_int),
            ("cbWndExtra", ctypes.c_int),
            ("hInstance", wintypes.HINSTANCE),
            ("hIcon", wintypes.HICON),
            ("hCursor", wintypes.HANDLE),
            ("hbrBackground", wintypes.HBRUSH),
            ("lpszMenuName", wintypes.LPCWSTR),
            ("lpszClassName", wintypes.LPCWSTR),
            ("hIconSm", wintypes.HICON),
        ]

    class _TRACKMOUSEEVENT(ctypes.Structure):
        _fields_ = [
            ("cbSize", wintypes.DWORD),
            ("dwFlags", wintypes.DWORD),
            ("hwndTrack", wintypes.HWND),
            ("dwHoverTime", wintypes.DWORD),
        ]

    class _MONITORINFO(ctypes.Structure):
        _fields_ = [
            ("cbSize", wintypes.DWORD),
            ("rcMonitor", wintypes.RECT),
            ("rcWork", wintypes.RECT),
            ("dwFlags", wintypes.DWORD),
        ]

    class _GUID(ctypes.Structure):
        _fields_ = [
            ("data1", ctypes.c_uint32),
            ("data2", ctypes.c_uint16),
            ("data3", ctypes.c_uint16),
            ("data4", ctypes.c_ubyte * 8),
        ]

    def _guid(text: str) -> _GUID:
        value = uuid.UUID(text)
        return _GUID(
            value.time_low,
            value.time_mid,
            value.time_hi_version,
            (ctypes.c_ubyte * 8)(*value.bytes[8:]),
        )

    _user32 = ctypes.WinDLL("user32", use_last_error=True)
    _kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _ole32 = ctypes.WinDLL("ole32")
    _dcomp = ctypes.WinDLL("dcomp")

    _user32.DefWindowProcW.argtypes = [
        wintypes.HWND,
        wintypes.UINT,
        wintypes.WPARAM,
        wintypes.LPARAM,
    ]
    _user32.DefWindowProcW.restype = _LRESULT
    _user32.RegisterClassExW.argtypes = [ctypes.POINTER(_WNDCLASSEXW)]
    _user32.RegisterClassExW.restype = wintypes.ATOM
    _user32.CreateWindowExW.argtypes = [
        wintypes.DWORD,
        wintypes.LPCWSTR,
        wintypes.LPCWSTR,
        wintypes.DWORD,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        wintypes.HWND,
        wintypes.HMENU,
        wintypes.HINSTANCE,
        wintypes.LPVOID,
    ]
    _user32.CreateWindowExW.restype = wintypes.HWND
    _user32.DestroyWindow.argtypes = [wintypes.HWND]
    _user32.DestroyWindow.restype = wintypes.BOOL
    _user32.GetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int]
    _user32.GetWindowLongPtrW.restype = ctypes.c_ssize_t
    _user32.SetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_ssize_t]
    _user32.SetWindowLongPtrW.restype = ctypes.c_ssize_t
    _user32.SetLayeredWindowAttributes.argtypes = [
        wintypes.HWND,
        wintypes.DWORD,
        wintypes.BYTE,
        wintypes.DWORD,
    ]
    _user32.SetLayeredWindowAttributes.restype = wintypes.BOOL
    _user32.SetWindowPos.argtypes = [
        wintypes.HWND,
        wintypes.HWND,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        wintypes.UINT,
    ]
    _user32.SetWindowPos.restype = wintypes.BOOL
    _user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
    _user32.ShowWindow.restype = wintypes.BOOL
    _user32.SetWindowDisplayAffinity.argtypes = [wintypes.HWND, wintypes.DWORD]
    _user32.SetWindowDisplayAffinity.restype = wintypes.BOOL
    _user32.SetProcessDpiAwarenessContext.argtypes = [ctypes.c_void_p]
    _user32.SetProcessDpiAwarenessContext.restype = wintypes.BOOL
    _user32.GetCursorPos.argtypes = [ctypes.POINTER(wintypes.POINT)]
    _user32.GetCursorPos.restype = wintypes.BOOL
    _user32.GetAsyncKeyState.argtypes = [ctypes.c_int]
    _user32.GetAsyncKeyState.restype = ctypes.c_short
    _user32.SetForegroundWindow.argtypes = [wintypes.HWND]
    _user32.SetForegroundWindow.restype = wintypes.BOOL
    _user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
    _user32.GetWindowRect.restype = wintypes.BOOL
    _user32.GetDpiForWindow.argtypes = [wintypes.HWND]
    _user32.GetDpiForWindow.restype = wintypes.UINT
    _user32.MonitorFromPoint.argtypes = [wintypes.POINT, wintypes.DWORD]
    _user32.MonitorFromPoint.restype = wintypes.HMONITOR
    _user32.GetMonitorInfoW.argtypes = [wintypes.HMONITOR, ctypes.POINTER(_MONITORINFO)]
    _user32.GetMonitorInfoW.restype = wintypes.BOOL
    _shcore = ctypes.WinDLL("shcore")
    _shcore.GetDpiForMonitor.argtypes = [
        wintypes.HMONITOR,
        ctypes.c_int,
        ctypes.POINTER(wintypes.UINT),
        ctypes.POINTER(wintypes.UINT),
    ]
    _shcore.GetDpiForMonitor.restype = ctypes.c_long
    _user32.ScreenToClient.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.POINT)]
    _user32.ScreenToClient.restype = wintypes.BOOL
    _user32.SetCapture.argtypes = [wintypes.HWND]
    _user32.SetCapture.restype = wintypes.HWND
    _user32.ReleaseCapture.restype = wintypes.BOOL
    _user32.SetFocus.argtypes = [wintypes.HWND]
    _user32.SetFocus.restype = wintypes.HWND
    _user32.GetFocus.restype = wintypes.HWND
    _user32.SetCursor.argtypes = [wintypes.HANDLE]
    _user32.SetCursor.restype = wintypes.HANDLE
    _user32.LoadCursorW.argtypes = [wintypes.HINSTANCE, ctypes.c_void_p]
    _user32.LoadCursorW.restype = wintypes.HANDLE
    _user32.TrackMouseEvent.argtypes = [ctypes.POINTER(_TRACKMOUSEEVENT)]
    _user32.TrackMouseEvent.restype = wintypes.BOOL
    _user32.PeekMessageW.argtypes = [
        ctypes.POINTER(wintypes.MSG),
        wintypes.HWND,
        wintypes.UINT,
        wintypes.UINT,
        wintypes.UINT,
    ]
    _user32.PeekMessageW.restype = wintypes.BOOL
    _user32.GetMessageW.argtypes = [
        ctypes.POINTER(wintypes.MSG),
        wintypes.HWND,
        wintypes.UINT,
        wintypes.UINT,
    ]
    _user32.GetMessageW.restype = wintypes.BOOL
    _user32.TranslateMessage.argtypes = [ctypes.POINTER(wintypes.MSG)]
    _user32.DispatchMessageW.argtypes = [ctypes.POINTER(wintypes.MSG)]
    _user32.DispatchMessageW.restype = _LRESULT
    _user32.PostThreadMessageW.argtypes = [
        wintypes.DWORD,
        wintypes.UINT,
        wintypes.WPARAM,
        wintypes.LPARAM,
    ]
    _user32.PostThreadMessageW.restype = wintypes.BOOL
    _user32.MsgWaitForMultipleObjects.argtypes = [
        wintypes.DWORD,
        ctypes.c_void_p,
        wintypes.BOOL,
        wintypes.DWORD,
        wintypes.DWORD,
    ]
    _user32.MsgWaitForMultipleObjects.restype = wintypes.DWORD
    _kernel32.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]
    _kernel32.GetModuleHandleW.restype = wintypes.HMODULE
    _kernel32.GetCurrentThreadId.restype = wintypes.DWORD
    _ole32.OleInitialize.argtypes = [ctypes.c_void_p]
    _ole32.OleInitialize.restype = ctypes.c_long
    _ole32.OleUninitialize.restype = None
    _dcomp.DCompositionCreateDevice2.argtypes = [
        ctypes.c_void_p,
        ctypes.POINTER(_GUID),
        ctypes.POINTER(ctypes.c_void_p),
    ]
    _dcomp.DCompositionCreateDevice2.restype = ctypes.c_long

    _QS_ALLINPUT = 0x04FF
    _WAIT_SLICE_MS = 50

    def _com_call(obj: int, index: int, *args: Any) -> int:
        """COM 객체의 vtable에서 index번째 함수를 부르고 HRESULT를 돌려줍니다. 인자는 모두 포인터 크기입니다."""
        vtable = ctypes.cast(obj, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
        prototype = ctypes.WINFUNCTYPE(
            ctypes.c_long, ctypes.c_void_p, *([ctypes.c_void_p] * len(args))
        )
        function = prototype(vtable[index])
        return int(function(obj, *args)) & 0xFFFFFFFF

    def _check(hresult: int, what: str) -> None:
        if hresult != 0:
            raise OSError(f"{what} 실패: 0x{hresult:08X}")

    def _release(obj: int | None) -> None:
        if obj:
            _com_call(obj, _VT_RELEASE)

    def _set_click_through(handle: int, is_passing: bool) -> None:
        """창이 클릭을 아래 창으로 넘기게 하거나, 다시 받게 합니다. 다른 스레드에서 불러도 됩니다."""
        style = _user32.GetWindowLongPtrW(handle, _GWL_EXSTYLE)
        wanted = style | WS_EX_TRANSPARENT if is_passing else style & ~WS_EX_TRANSPARENT
        if wanted != style:
            _user32.SetWindowLongPtrW(handle, _GWL_EXSTYLE, wanted)

    def _monitor_area(x: int, y: int, *, nearest: bool) -> MonitorArea | None:
        """
        한 점이 놓인 모니터에서 창을 놓을 수 있는 자리(작업 표시줄을 뺀 곳)와 배율을 읽습니다.

        @param x: 가로 자리(실제 화소)
        @param y: 세로 자리
        @param nearest: 그 점에 모니터가 없을 때 가장 가까운 모니터를 고를지
        @returns: 모니터의 자리와 배율. 모니터가 없거나 읽지 못하면 None
        """
        flag = _MONITOR_DEFAULTTONEAREST if nearest else _MONITOR_DEFAULTTONULL
        monitor = _user32.MonitorFromPoint(wintypes.POINT(x, y), flag)
        if not monitor:
            return None
        info = _MONITORINFO()
        info.cbSize = ctypes.sizeof(_MONITORINFO)
        if not _user32.GetMonitorInfoW(monitor, ctypes.byref(info)):
            return None
        dpi_x = wintypes.UINT(_DEFAULT_DPI)
        dpi_y = wintypes.UINT(_DEFAULT_DPI)
        _shcore.GetDpiForMonitor(
            monitor, _MDT_EFFECTIVE_DPI, ctypes.byref(dpi_x), ctypes.byref(dpi_y)
        )
        work = info.rcWork
        width = work.right - work.left
        height = work.bottom - work.top
        if width <= 0 or height <= 0:
            return None
        return MonitorArea(
            rect=ScreenRect(left=work.left, top=work.top, width=width, height=height),
            scale=(int(dpi_x.value) or _DEFAULT_DPI) / _DEFAULT_DPI,
        )

    def _window_origin(handle: int) -> tuple[int, int]:
        """창의 왼쪽 위 자리(실제 화소)를 읽습니다."""
        rect = wintypes.RECT()
        _user32.GetWindowRect(handle, ctypes.byref(rect))
        return (rect.left, rect.top)

    def _is_mouse_button_down() -> bool:
        """마우스 단추가 하나라도 눌려 있는지 봅니다."""
        return any(_user32.GetAsyncKeyState(key) & _KEY_IS_DOWN for key in _MOUSE_BUTTON_KEYS)

    class _UiThread:
        """
        창과 WebView2를 다루는 주 스레드. 다른 스레드는 `call`로 할 일을 넘기고 끝나기를 기다립니다.

        WebView2의 비동기 작업은 이 스레드의 메시지 고리로 끝을 알리므로, 기다리는 동안에도 메시지를 돌립니다.
        """

        @dataclass
        class _Job:
            work: Callable[[], Any]
            done: threading.Event
            result: Any = None
            error: BaseException | None = None

        def __init__(self) -> None:
            self._thread_id = int(_kernel32.GetCurrentThreadId())
            self._jobs: deque[_UiThread._Job] = deque()
            self._lock = threading.Lock()
            self._is_running_jobs = False

        def is_current(self) -> bool:
            return int(_kernel32.GetCurrentThreadId()) == self._thread_id

        def call(self, work: Callable[[], Any]) -> Any:
            """주 스레드에서 `work`를 부르고 그 값을 돌려줍니다. 주 스레드에서 부르면 바로 부릅니다."""
            if self.is_current():
                return work()
            job = _UiThread._Job(work=work, done=threading.Event())
            with self._lock:
                self._jobs.append(job)
            if not _user32.PostThreadMessageW(self._thread_id, _WM_APP_CALL, 0, 0):
                raise OSError(f"주 스레드에 일을 넘기지 못했습니다: {ctypes.get_last_error()}")
            job.done.wait()
            if job.error is not None:
                raise job.error
            return job.result

        def stop(self) -> None:
            """메시지 고리를 끝냅니다. 어느 스레드에서 불러도 됩니다."""
            _user32.PostThreadMessageW(self._thread_id, _WM_QUIT, 0, 0)

        def run_jobs(self) -> None:
            """넘겨받은 일을 차례로 합니다. 일을 하는 중에 다시 불리면(기다리며 메시지를 돌릴 때) 넘어갑니다."""
            if self._is_running_jobs:
                return
            self._is_running_jobs = True
            try:
                while True:
                    with self._lock:
                        if not self._jobs:
                            return
                        job = self._jobs.popleft()
                    try:
                        job.result = job.work()
                    except BaseException as error:  # 넘긴 스레드에서 다시 던집니다.
                        job.error = error
                    finally:
                        job.done.set()
            finally:
                self._is_running_jobs = False

        def _handle(self, message: wintypes.MSG) -> bool:
            """메시지 하나를 처리합니다. 고리를 끝내야 하면 False."""
            if message.message == _WM_QUIT:
                return False
            if not message.hWnd and message.message == _WM_APP_CALL:
                self.run_jobs()
                return True
            _user32.TranslateMessage(ctypes.byref(message))
            _user32.DispatchMessageW(ctypes.byref(message))
            return True

        def wait_for(
            self, is_done: Callable[[], bool], what: str, seconds: float = _CREATE_WAIT_SECONDS
        ) -> None:
            """메시지를 돌리며 `is_done`이 참이 되기를 기다립니다(WebView2의 비동기 작업)."""
            deadline = time.monotonic() + seconds
            message = wintypes.MSG()
            while not is_done():
                if time.monotonic() > deadline:
                    raise TimeoutError(f"{what}을(를) 기다리다 시간이 지났습니다")
                _user32.MsgWaitForMultipleObjects(0, None, False, _WAIT_SLICE_MS, _QS_ALLINPUT)
                while _user32.PeekMessageW(ctypes.byref(message), None, 0, 0, _PM_REMOVE):
                    if message.message == _WM_QUIT:
                        # 끝내라는 뜻은 바깥 고리가 받도록 다시 넣어 둡니다.
                        self.stop()
                        raise TimeoutError(f"{what}을(를) 기다리는 중에 끝내라는 요청을 받았습니다")
                    self._handle(message)

        def loop(self) -> None:
            """끝내라고 할 때까지 메시지 고리를 돌립니다."""
            message = wintypes.MSG()
            while _user32.GetMessageW(ctypes.byref(message), None, 0, 0) > 0:
                if not self._handle(message):
                    break
                # 일을 하던 중에 들어온 일을 놓치지 않게 한 번 더 봅니다.
                self.run_jobs()

    class _Composition:
        """DirectComposition 장치. 창마다 대상과 층을 만들어 WebView2를 붙입니다."""

        def __init__(self) -> None:
            device = ctypes.c_void_p()
            iid = _guid(_IID_IDCOMPOSITION_DEVICE)
            _check(
                _dcomp.DCompositionCreateDevice2(None, ctypes.byref(iid), ctypes.byref(device))
                & 0xFFFFFFFF,
                "DCompositionCreateDevice2",
            )
            self._device = int(device.value or 0)

        def attach(self, handle: int) -> tuple[int, int]:
            """창에 대상과 뿌리 층을 만듭니다. (대상, 층)을 돌려줍니다."""
            target = ctypes.c_void_p()
            _check(
                _com_call(
                    self._device,
                    _VT_DEVICE_CREATE_TARGET_FOR_HWND,
                    ctypes.c_void_p(handle),
                    ctypes.c_void_p(1),  # 창의 다른 내용 위에 그립니다.
                    ctypes.c_void_p(ctypes.addressof(target)),
                ),
                "CreateTargetForHwnd",
            )
            visual = ctypes.c_void_p()
            _check(
                _com_call(
                    self._device,
                    _VT_DEVICE_CREATE_VISUAL,
                    ctypes.c_void_p(ctypes.addressof(visual)),
                ),
                "CreateVisual",
            )
            _check(_com_call(int(target.value or 0), _VT_TARGET_SET_ROOT, visual), "SetRoot")
            return int(target.value or 0), int(visual.value or 0)

        def commit(self) -> None:
            _check(_com_call(self._device, _VT_DEVICE_COMMIT), "Commit")

        def close(self) -> None:
            _release(self._device)
            self._device = 0

    class _Dotnet:
        """pywebview에 든 WebView2의 .NET 어셈블리를 읽어 둡니다. 주 스레드에서 한 번 만듭니다."""

        def __init__(self) -> None:
            library = Path(webview.__file__).parent / "lib"
            # WebView2의 .NET 어셈블리가 로더(WebView2Loader.dll)를 찾을 수 있게 합니다.
            loader_folder = library / "runtimes" / "win-x64" / "native"
            os.environ["PATH"] = str(loader_folder) + os.pathsep + os.environ.get("PATH", "")
            import clr

            clr.AddReference("System.Drawing")
            clr.AddReference(str(library / "Microsoft.Web.WebView2.Core.dll"))
            import System
            import System.Drawing
            import System.Runtime.InteropServices
            from Microsoft.Web.WebView2 import Core

            self.system = System
            self.drawing = System.Drawing
            self.interop = System.Runtime.InteropServices
            self.core = Core

    @dataclass
    class _Window:
        """만들어 둔 창 하나."""

        key: str
        kind: WindowKind
        style: WindowStyle
        handle: int
        origin: str | None
        target: int = 0
        visual: int = 0
        controller: Any = None
        gate: InputGate | None = None
        is_hovered: bool = False
        # 아래는 판의 창에서만 씁니다.
        # 화면(웹)이 알린 내용의 크기와 자리. 아직 듣지 못했으면 None(창을 띄우지 않음)
        frame: PanelFrame | None = None
        # 끌어 옮길 수 있는 자리(제목 줄)
        drag: DragRegions = field(default_factory=DragRegions)
        # 호스트 에이전트가 띄우라고 했는지(최대화 모드). 내용이 있어야 실제로 띄웁니다.
        is_wanted: bool = False
        # 지금 놓아 둔 자리와 크기, 실제로 띄워 두었는지
        rect: ScreenRect | None = None
        is_shown: bool = False
        # 창의 크기를 정한 배율. 창 안의 화면도 이 배율로 그립니다(Windows가 보는 창의 배율과 다를 수 있음).
        scale: float = 1.0

    class _CompositionBackend:
        """WebView2를 직접 합성한 창으로 `WindowBackend` 약속을 지킵니다. 공개 함수는 아무 스레드에서나 부릅니다."""

        def __init__(
            self, title: str, *, passes_clicks: bool, ui: _UiThread, user_data_folder: str
        ) -> None:
            self._title = title
            self._passes_clicks = passes_clicks
            self._ui = ui
            self._user_data_folder = user_data_folder
            self._windows: dict[str, _Window] = {}
            self._by_handle: dict[int, _Window] = {}
            self._places: dict[str, WindowOrder] = {}
            # 판 밖의 클릭을 넘기는 창마다의 입력 가림. 마우스를 살피는 스레드와 함께 씁니다.
            self._gates = GateBoard()
            # 판의 창: 늘 위에 둘지, 지금 끌고 있는 창과 잡은 자리, 웹이 받아 적기 전의 옮긴 자리.
            self._panels_on_top = True
            self._dragging_key: str | None = None
            self._grab = (0, 0)
            self._pending_places = PendingPlaces()
            self._dotnet: _Dotnet | None = None
            self._composition: _Composition | None = None
            self._environment: Any = None
            self._window_procedure = _WNDPROC(self._window_procedure_of)
            self._instance = _kernel32.GetModuleHandleW(None)
            self._class_registered = False

        # ── 준비와 정리(주 스레드) ─────────────────────────────

        def start(self) -> None:
            """창의 종류, DirectComposition, WebView2의 환경을 준비합니다. 주 스레드에서 부릅니다."""
            self._register_class()
            self._dotnet = _Dotnet()
            self._composition = _Composition()
            core = self._dotnet.core
            # 생성자에 인자를 주면 pythonnet이 다른 꼴의 생성자를 고르므로 속성으로 넣습니다.
            options = core.CoreWebView2EnvironmentOptions()
            options.AdditionalBrowserArguments = "--disable-features=ElasticOverscroll"
            task = core.CoreWebView2Environment.CreateAsync(None, self._user_data_folder, options)
            self._ui.wait_for(lambda: bool(task.IsCompleted), "WebView2 환경")
            if task.IsFaulted:
                raise RuntimeError(f"WebView2 환경을 만들지 못했습니다: {task.Exception}")
            self._environment = task.Result

        def close_all(self) -> None:
            """창을 모두 닫고 DirectComposition을 놓습니다. 주 스레드에서 부릅니다."""
            for key in list(self._windows):
                self._destroy_now(key)
            if self._composition is not None:
                self._composition.close()
                self._composition = None

        def _register_class(self) -> None:
            if self._class_registered:
                return
            window_class = _WNDCLASSEXW(
                ctypes.sizeof(_WNDCLASSEXW),
                0,
                self._window_procedure,
                0,
                0,
                self._instance,
                None,
                _user32.LoadCursorW(None, ctypes.c_void_p(_IDC_ARROW)),
                None,
                None,
                _WINDOW_CLASS,
                None,
            )
            if not _user32.RegisterClassExW(ctypes.byref(window_class)):
                raise OSError(f"창의 종류를 등록하지 못했습니다: {ctypes.get_last_error()}")
            self._class_registered = True

        # ── WindowBackend ─────────────────────────────────────

        def create(self, order: WindowOrder, *, is_capture_excluded: bool) -> None:
            """창을 감춘 채로 만들고 주소를 엽니다."""
            self._ui.call(lambda: self._create_now(order, is_capture_excluded=is_capture_excluded))

        def place(self, order: WindowOrder) -> None:
            """창을 주문의 자리와 크기로 옮깁니다. 실제 화소로 정합니다."""
            self._ui.call(lambda: self._place_now(order))

        def set_visible(self, key: str, is_visible: bool) -> None:
            """창을 띄우거나 감춥니다. 막과 마크의 창은 포커스를 가져가지 않고 띄웁니다."""
            self._ui.call(lambda: self._set_visible_now(key, is_visible))

        def set_capture_excluded(self, key: str, is_excluded: bool) -> None:
            """이미 만든 막과 마크의 창을 화면 캡처에서 빼거나 다시 넣습니다. 입력을 받는 창은 그대로 둡니다."""
            self._ui.call(lambda: self._set_capture_excluded_now(key, is_excluded))

        def set_panels_on_top(self, is_on_top: bool) -> None:
            """판의 창을 늘 다른 창 위에 둘지를 바꿉니다. 이미 만든 창에도 입힙니다(UX-01)."""
            self._ui.call(lambda: self._set_panels_on_top_now(is_on_top))

        def destroy(self, key: str) -> None:
            """창을 닫습니다."""
            self._ui.call(lambda: self._destroy_now(key))

        def watch_cursor(self, stop: threading.Event) -> None:
            """
            멈추라고 할 때까지 마우스의 자리를 살펴, 판 밖에 있으면 클릭을 아래 창으로 넘기게 합니다(UI-15).

            @param stop: 켜지면 살피기를 끝냅니다.
            """
            point = wintypes.POINT()
            while not stop.wait(_CURSOR_WATCH_SECONDS):
                try:
                    if not _user32.GetCursorPos(ctypes.byref(point)):
                        continue
                    changes = self._gates.sweep(
                        point.x, point.y, is_button_down=_is_mouse_button_down()
                    )
                    for key, accepts in changes:
                        window = self._windows.get(key)
                        if window is not None:
                            _set_click_through(window.handle, not accepts)
                except Exception:
                    # 창이 닫히는 순간과 겹칠 수 있습니다. 다음 차례에 다시 봅니다.
                    logger.exception("마우스의 자리를 살피지 못했습니다")

        # ── 주 스레드에서 하는 일 ───────────────────────────────

        def _create_now(self, order: WindowOrder, *, is_capture_excluded: bool) -> None:
            if self._dotnet is None or self._composition is None or self._environment is None:
                raise RuntimeError("창을 그릴 준비가 되지 않았습니다")
            style = window_style(
                order.kind, passes_clicks=self._passes_clicks, panels_on_top=self._panels_on_top
            )
            # 판의 창은 내용의 크기를 듣기 전이라, 우선 정해 둔 크기로 감춘 채 만듭니다.
            is_panel = order.kind is WindowKind.PANEL
            width, height = _PANEL_INITIAL_SIZE if is_panel else (order.width, order.height)
            handle = _user32.CreateWindowExW(
                style.ex_style,
                _WINDOW_CLASS,
                self._title,
                _WS_POPUP,
                order.left,
                order.top,
                width,
                height,
                None,
                None,
                self._instance,
                None,
            )
            if not handle:
                raise OSError(f"창을 만들지 못했습니다: {ctypes.get_last_error()}")
            window = _Window(
                key=order.key,
                kind=order.kind,
                style=style,
                handle=int(handle),
                origin=origin_of(order.url),
                gate=InputGate() if style.is_gated else None,
            )
            self._windows[order.key] = window
            self._by_handle[window.handle] = window
            try:
                self._prepare_window(window, order, is_capture_excluded=is_capture_excluded)
            except BaseException:
                self._destroy_now(order.key)
                raise

        def _prepare_window(
            self, window: _Window, order: WindowOrder, *, is_capture_excluded: bool
        ) -> None:
            if self._dotnet is None or self._composition is None:
                raise RuntimeError("창을 그릴 준비가 되지 않았습니다")
            dotnet = self._dotnet
            # 1) 겹쳐 그리는 창은 불투명도를 정해 줘야 그려집니다. 반투명은 웹이 그리므로 창은 불투명하게 둡니다.
            if window.style.ex_style & WS_EX_LAYERED:
                _user32.SetLayeredWindowAttributes(window.handle, 0, _OPAQUE, _LWA_ALPHA)
            # 막과 마크의 창은 화면 캡처에서 뺍니다.
            if not window.style.takes_input and is_capture_excluded:
                _user32.SetWindowDisplayAffinity(window.handle, _WDA_EXCLUDEFROMCAPTURE)

            # 2) DirectComposition의 층을 창에 붙이고, 그 층에 WebView2를 그리게 합니다.
            window.target, window.visual = self._composition.attach(window.handle)
            task = self._environment.CreateCoreWebView2CompositionControllerAsync(
                dotnet.system.IntPtr(window.handle)
            )
            self._ui.wait_for(lambda: bool(task.IsCompleted), "WebView2 화면")
            if task.IsFaulted:
                raise RuntimeError(f"WebView2 화면을 만들지 못했습니다: {task.Exception}")
            controller = task.Result
            window.controller = controller
            controller.RootVisualTarget = dotnet.interop.Marshal.GetObjectForIUnknown(
                dotnet.system.IntPtr(window.visual)
            )
            controller.DefaultBackgroundColor = dotnet.drawing.Color.Transparent
            is_panel = window.kind is WindowKind.PANEL
            width, height = _PANEL_INITIAL_SIZE if is_panel else (order.width, order.height)
            controller.Bounds = dotnet.drawing.Rectangle(0, 0, width, height)
            if is_panel:
                # 판의 창은 두 모니터에 걸칠 수 있어, 화면을 그리는 배율을 Windows에 맡기지 않고 창의 크기를
                # 정한 배율로 직접 맞춥니다(맡기면 걸친 넓이에 따라 창의 크기와 다른 배율로 그려질 수 있음).
                try:
                    controller.ShouldDetectMonitorScaleChanges = False
                except Exception:
                    logger.exception(
                        "화면의 배율을 직접 정하도록 바꾸지 못했습니다: %s", window.key
                    )
            controller.IsVisible = True
            self._composition.commit()

            # 3) 브라우저다운 것(오른쪽 단추 메뉴, 개발 도구, 확대, 새로 고침 단축키)은 끕니다.
            browser = controller.CoreWebView2
            settings = browser.Settings
            settings.AreDefaultContextMenusEnabled = False
            settings.AreDevToolsEnabled = False
            settings.IsStatusBarEnabled = False
            settings.IsZoomControlEnabled = False
            settings.AreBrowserAcceleratorKeysEnabled = False

            key = window.key
            controller.CursorChanged += lambda _sender, _args: self._on_cursor_changed(key)
            browser.ProcessFailed += lambda _sender, args: logger.error(
                "WebView2 프로세스가 멈췄습니다(%s): %s", key, args.ProcessFailedKind
            )

            # 4) 판 밖의 클릭을 넘기는 창에는 화면이 입력을 받는 자리를 알릴 함수를, 판의 창에는 내용의 크기와
            #    끌 수 있는 자리를 알릴 함수를 넣어 둡니다.
            if window.gate is not None:
                self._gates.add(key, window.gate)
            if window.gate is not None or is_panel:
                script_task = browser.AddScriptToExecuteOnDocumentCreatedAsync(BRIDGE_SCRIPT)
                self._ui.wait_for(lambda: bool(script_task.IsCompleted), "화면에 넣는 스크립트")
                browser.WebMessageReceived += lambda _sender, args: self._on_web_message(key, args)

            # 5) 주소를 엽니다. 창은 감춘 채로 두었다가 띄우라고 할 때 띄웁니다.
            browser.Navigate(order.url)
            self._place_now(order)

        def _place_now(self, order: WindowOrder) -> None:
            window = self._windows.get(order.key)
            if window is None:
                return
            self._places[order.key] = order
            # 판의 창의 주문은 처음 자리를 재는 모니터입니다. 창의 자리와 크기는 내용에 맞춰 따로 정합니다.
            if window.kind is WindowKind.PANEL:
                self._layout_panels_now()
                return
            self._gates.set_place(order.key, order.left, order.top)
            # 늘 위에 두는 창이 아니면 순서를 건드리지 않습니다.
            after = _HWND_TOPMOST if window.style.stays_on_top else _HWND_TOP
            flags = _SWP_NOACTIVATE | (0 if window.style.stays_on_top else _SWP_NOZORDER)
            _user32.SetWindowPos(
                window.handle,
                wintypes.HWND(after),
                order.left,
                order.top,
                order.width,
                order.height,
                flags,
            )
            if window.controller is not None and self._dotnet is not None:
                window.controller.Bounds = self._dotnet.drawing.Rectangle(
                    0, 0, order.width, order.height
                )

        def _set_visible_now(self, key: str, is_visible: bool) -> None:
            window = self._windows.get(key)
            if window is None:
                return
            # 판의 창은 띄우라고 해도 내용이 있어야 띄웁니다.
            if window.kind is WindowKind.PANEL:
                window.is_wanted = is_visible
                self._layout_panels_now()
                return
            self._gates.set_visible(key, is_visible)
            if not is_visible:
                _user32.ShowWindow(window.handle, _SW_HIDE)
                return
            # 입력을 받는 창은 앞으로 가져오고, 막과 마크의 창은 포커스를 가져가지 않고 띄웁니다.
            _user32.ShowWindow(
                window.handle, _SW_SHOW if window.style.takes_input else _SW_SHOWNOACTIVATE
            )
            # 띄우는 사이에 Windows가 순서를 바꿨을 수 있어 자리와 순서를 다시 맞춥니다.
            place = self._places.get(key)
            if place is not None:
                self._place_now(place)

        def _set_capture_excluded_now(self, key: str, is_excluded: bool) -> None:
            window = self._windows.get(key)
            if window is None or window.style.takes_input:
                return
            affinity = _WDA_EXCLUDEFROMCAPTURE if is_excluded else _WDA_NONE
            _user32.SetWindowDisplayAffinity(window.handle, affinity)

        def _destroy_now(self, key: str) -> None:
            window = self._windows.pop(key, None)
            self._places.pop(key, None)
            self._gates.remove(key)
            if window is None:
                return
            if self._dragging_key == key:
                self._dragging_key = None
                _user32.ReleaseCapture()
            # 닫는 동안 창이 포커스를 다시 받아도 닫힌 화면에 넘기지 않게, 화면을 먼저 떼어 둡니다.
            controller, window.controller = window.controller, None
            if controller is not None:
                try:
                    controller.Close()
                except Exception:
                    logger.exception("WebView2 화면을 닫지 못했습니다: %s", key)
            _release(window.visual)
            _release(window.target)
            self._by_handle.pop(window.handle, None)
            _user32.DestroyWindow(window.handle)

        # ── WebView2와 창의 사건(주 스레드) ────────────────────

        def _on_web_message(self, key: str, args: Any) -> None:
            window = self._windows.get(key)
            if window is None:
                return
            try:
                message = read_web_message(
                    str(args.Source), window.origin, str(args.WebMessageAsJson)
                )
            except Exception:
                logger.exception("화면이 보낸 메시지를 읽지 못했습니다: %s", key)
                return
            if message is None:
                return
            kind, payload = message
            # 입력을 받는 자리의 보고는 판 밖의 클릭을 넘기는 창에서만 받습니다.
            if kind == _SOLID_REGIONS_KIND:
                rects = parse_solid_report(payload)
                if window.gate is not None and rects is not None:
                    window.gate.report(rects)
                return
            # 나머지는 판의 창이 보내는 것입니다.
            if window.kind is WindowKind.PANEL:
                self._on_panel_message(window, kind, payload)

        # ── 판의 창(주 스레드) ─────────────────────────────────

        def _on_panel_message(self, window: _Window, kind: str, payload: object) -> None:
            """판의 창이 알린 내용의 크기, 끌 수 있는 자리, 화살표 키로 옮기기를 처리합니다."""
            if kind == WINDOW_FRAME_KIND:
                frame = parse_panel_frame(payload)
                if frame is None:
                    return
                frame = self._pending_places.settle(frame)
                if frame != window.frame:
                    window.frame = frame
                    self._layout_panels_now()
                return
            if kind == DRAG_REGIONS_KIND:
                regions = parse_drag_regions(payload)
                if regions is not None:
                    window.drag = regions
                return
            if kind == NUDGE_WINDOW_KIND:
                distance = read_nudge(payload)
                if distance is None or window.rect is None or not window.is_shown:
                    return
                scale = window.scale
                left, top = _window_origin(window.handle)
                self._settle_panel(
                    window, (left + round(distance[0] * scale), top + round(distance[1] * scale))
                )

        def _home_areas(self) -> dict[str, MonitorArea]:
            """
            판의 창마다 처음 자리를 재는 모니터(창의 주문에 적힌 모니터)의 자리와 배율을 읽습니다.
            주 모니터의 판은 주 모니터에서, 보조 모니터의 판은 보조 모니터에서 잽니다.
            """
            areas: dict[str, MonitorArea] = {}
            for key, window in self._windows.items():
                order = self._places.get(key)
                if window.kind is not WindowKind.PANEL or order is None:
                    continue
                area = _monitor_area(
                    order.left + order.width // 2, order.top + order.height // 2, nearest=True
                )
                if area is not None:
                    areas[key] = area
            return areas

        def _layout_panels_now(self) -> None:
            """판의 창마다 자리와 크기를 다시 정해 옮기고, 내용이 있는 창만 띄웁니다."""
            panels = {
                key: window
                for key, window in self._windows.items()
                if window.kind is WindowKind.PANEL
            }
            homes = self._home_areas()
            # 처음 자리의 모니터를 읽지 못한 창은 다른 판의 모니터(주문의 첫 판)에서 잽니다.
            home = next(iter(homes.values()), None)
            spots: dict[str, PanelSpot] = {}
            if home is not None:
                frames = {
                    key: window.frame
                    for key, window in panels.items()
                    if window.is_wanted and window.frame is not None
                }
                spots = place_panels(
                    frames,
                    home,
                    lambda x, y: _monitor_area(x, y, nearest=False),
                    lambda x, y: _monitor_area(x, y, nearest=True),
                    homes=homes,
                )
            for key, window in panels.items():
                spot = spots.get(key)
                if spot is None:
                    if window.is_shown:
                        _user32.ShowWindow(window.handle, _SW_HIDE)
                        window.is_shown = False
                    continue
                # 끌고 있는 창은 마우스를 따라가는 중이라 건드리지 않습니다.
                is_moved = spot.rect != window.rect or spot.scale != window.scale
                if key != self._dragging_key and is_moved:
                    self._move_panel(window, spot)
                if not window.is_shown:
                    self._show_panel(window)

        def _show_panel(self, window: _Window) -> None:
            """
            판의 창을 띄웁니다. 사용자가 연 창(메뉴, 기능 창)만 포커스를 받고, 내용이 생겨 뜨는 판은
            하던 일의 포커스를 가져가지 않습니다.
            """
            window.is_shown = True
            takes_focus = window.frame is not None and window.frame.takes_focus
            if not takes_focus:
                _user32.ShowWindow(window.handle, _SW_SHOWNOACTIVATE)
                return
            _user32.ShowWindow(window.handle, _SW_SHOW)
            _user32.SetForegroundWindow(window.handle)

        def _move_panel(self, window: _Window, spot: PanelSpot) -> None:
            """판의 창을 정한 자리와 크기로 옮기고, 그 안의 화면도 같은 크기와 배율로 맞춥니다."""
            rect = spot.rect
            window.rect = rect
            self._set_view_scale(window, spot.scale)
            # 순서는 건드리지 않습니다. 내용의 크기가 바뀔 때마다 다른 판 위로 올라오면 안 됩니다.
            _user32.SetWindowPos(
                window.handle,
                None,
                rect.left,
                rect.top,
                rect.width,
                rect.height,
                _SWP_NOACTIVATE | _SWP_NOZORDER,
            )
            self._fit_view(window, rect.width, rect.height)
            self._tell_view_it_moved(window)

        def _tell_view_it_moved(self, window: _Window) -> None:
            """
            창이 옮겨졌다고 그 안의 화면에 알립니다.

            창 없이 직접 합성하는 화면은 창의 자리를 스스로 알지 못해, 알려 주지 않으면 화면이 읽는
            마우스의 화면 좌표(screenX, screenY)가 옮기기 전의 자리로 셈해집니다. 모서리를 끌어 크기를
            바꿀 때(UX-02) 그 좌표로 끈 거리를 셉니다.
            """
            if window.controller is None:
                return
            try:
                window.controller.NotifyParentWindowPositionChanged()
            except Exception:
                logger.exception("창이 옮겨진 것을 화면에 알리지 못했습니다: %s", window.key)

        def _set_view_scale(self, window: _Window, scale: float) -> None:
            """창 안의 화면을 그리는 배율을 창의 크기를 정한 배율로 맞춥니다."""
            window.scale = scale
            if window.controller is None:
                return
            try:
                if abs(float(window.controller.RasterizationScale) - scale) > _SCALE_TOLERANCE:
                    window.controller.RasterizationScale = scale
            except Exception:
                logger.exception("화면의 배율을 맞추지 못했습니다: %s", window.key)

        def _fit_view(self, window: _Window, width: int, height: int) -> None:
            if window.controller is not None and self._dotnet is not None:
                window.controller.Bounds = self._dotnet.drawing.Rectangle(0, 0, width, height)

        def _set_panels_on_top_now(self, is_on_top: bool) -> None:
            self._panels_on_top = is_on_top
            after = _HWND_TOPMOST if is_on_top else _HWND_NOTOPMOST
            for window in self._windows.values():
                if window.kind is not WindowKind.PANEL:
                    continue
                window.style = window_style(
                    window.kind, passes_clicks=self._passes_clicks, panels_on_top=is_on_top
                )
                _user32.SetWindowPos(
                    window.handle,
                    wintypes.HWND(after),
                    0,
                    0,
                    0,
                    0,
                    _SWP_NOMOVE | _SWP_NOSIZE | _SWP_NOACTIVATE,
                )

        def _settle_panel(self, window: _Window, place: tuple[int, int]) -> None:
            """
            옮긴 자리를 그 창의 자리로 삼고, 웹에 알려 기억하게 합니다(UI-17).

            @param window: 옮긴 창
            @param place: 창의 왼쪽 위 자리(실제 화소)
            """
            if window.frame is None:
                return
            name = window.frame.name
            window.frame = replace(window.frame, place=place)
            self._pending_places.hold(name, place)
            # 자리를 다시 정합니다. 옮긴 창은 화면 안으로 맞추고, 같은 쌓음의 다른 창은 빈 자리를 메웁니다.
            window.rect = None
            self._layout_panels_now()
            if window.controller is not None:
                try:
                    window.controller.CoreWebView2.PostWebMessageAsJson(
                        moved_message(name, place[0], place[1])
                    )
                except Exception:
                    logger.exception("옮긴 자리를 화면에 알리지 못했습니다: %s", window.key)

        def _end_drag(self, window: _Window) -> None:
            self._dragging_key = None
            # 끄는 동안에는 창만 옮겼으므로, 놓은 자리를 그 안의 화면에도 알립니다.
            self._tell_view_it_moved(window)
            self._settle_panel(window, _window_origin(window.handle))

        def _handle_panel_message(
            self, window: _Window, message: int, wparam: int, lparam: int
        ) -> bool:
            """
            판의 창을 제목 줄로 끌어 옮기는 일을 처리합니다. 처리했으면 True(화면에 넘기지 않음).

            Windows에 창 옮기기를 맡기지 않고 마우스를 따라 직접 옮깁니다. 맡기면 옮기는 동안 이 스레드가
            Windows의 고리에 묶여 다른 창의 주문을 처리하지 못합니다.
            """
            is_dragging = self._dragging_key == window.key
            if message == _WM_DPICHANGED:
                # 창의 크기와 배율은 창의 왼쪽 위 귀퉁이가 놓인 모니터로 직접 정하므로, Windows가 권하는 크기는
                # 따르지 않습니다. 끄는 중이 아니면(설정에서 모니터의 배율을 바꿨을 때) 새 배율로 다시 정합니다.
                if not is_dragging:
                    self._layout_panels_now()
                return True
            if message == WM_LBUTTONDOWN and not is_dragging:
                scale = window.scale
                pressed = (_signed_word(lparam), _signed_word(lparam >> 16))
                if not window.drag.hits(pressed[0] / scale, pressed[1] / scale):
                    return False
                # 잡은 자리는 누른 그 점입니다(창에 테두리가 없어 창의 왼쪽 위에서 잰 값과 같음). 지금의 마우스
                # 자리로 재면, 누른 뒤 이 메시지를 처리하기까지 마우스가 움직인 만큼 창이 뒤처집니다.
                self._grab = pressed
                self._dragging_key = window.key
                _user32.SetCapture(window.handle)
                return True
            if not is_dragging:
                return False
            if message == WM_MOUSEMOVE:
                # 잡은 자리가 마우스 아래에 그대로 있게 창을 옮깁니다.
                cursor = wintypes.POINT()
                _user32.GetCursorPos(ctypes.byref(cursor))
                self._drag_panel_to(window, cursor.x, cursor.y)
                return True
            if message == WM_LBUTTONUP:
                _user32.ReleaseCapture()
                # 마우스를 놓으면 아래의 WM_CAPTURECHANGED가 끌기를 끝냅니다. 오지 않을 때를 대비해 여기서도 끝냅니다.
                if self._dragging_key == window.key:
                    self._end_drag(window)
                return True
            if message == _WM_CAPTURECHANGED:
                # 다른 창이 마우스를 가져갔습니다(Alt+Tab 따위). 지금 자리에서 끌기를 끝냅니다.
                self._end_drag(window)
                return True
            # 끄는 동안의 다른 마우스 메시지는 화면에 넘기지 않습니다.
            return message in FORWARDED_MOUSE_MESSAGES

        def _drag_panel_to(self, window: _Window, cursor_x: int, cursor_y: int) -> None:
            """
            끄는 창을 마우스의 자리에 맞춰 옮깁니다.

            창의 왼쪽 위 귀퉁이가 배율이 다른 모니터로 넘어가면 그 배율로 크기를 다시 정하고, 잡은 곳이 마우스
            아래에 남게 잡은 자리도 같은 비율로 맞춥니다. 놓았을 때 자리를 정하는 기준(`place_panels`)과 같아서
            놓는 순간에 크기가 바뀌지 않습니다.
            """
            left = cursor_x - self._grab[0]
            top = cursor_y - self._grab[1]
            area = _monitor_area(left, top, nearest=True)
            is_rescaled = (
                area is not None
                and window.frame is not None
                and abs(area.scale - window.scale) > _SCALE_TOLERANCE
            )
            if not is_rescaled or area is None or window.frame is None:
                _user32.SetWindowPos(
                    window.handle,
                    None,
                    left,
                    top,
                    0,
                    0,
                    _SWP_NOSIZE | _SWP_NOZORDER | _SWP_NOACTIVATE,
                )
                return
            ratio = area.scale / window.scale
            self._grab = (round(self._grab[0] * ratio), round(self._grab[1] * ratio))
            width, height = panel_size(window.frame, area.scale)
            self._set_view_scale(window, area.scale)
            _user32.SetWindowPos(
                window.handle,
                None,
                cursor_x - self._grab[0],
                cursor_y - self._grab[1],
                width,
                height,
                _SWP_NOZORDER | _SWP_NOACTIVATE,
            )
            self._fit_view(window, width, height)

        def _apply_cursor(self, window: _Window) -> None:
            if window.controller is None:
                return
            cursor = int(window.controller.Cursor.ToInt64())
            if cursor:
                _user32.SetCursor(wintypes.HANDLE(cursor))

        def _on_cursor_changed(self, key: str) -> None:
            window = self._windows.get(key)
            if window is not None and window.is_hovered:
                self._apply_cursor(window)

        def _forward_mouse(self, window: _Window, message: int, wparam: int, lparam: int) -> bool:
            """마우스 메시지를 WebView2에 넘깁니다. 넘겼으면 True."""
            mouse = mouse_input_of(message, wparam, lparam)
            if mouse is None or window.controller is None or self._dotnet is None:
                return False
            x, y = mouse.x, mouse.y
            if mouse.is_screen_point:
                point = wintypes.POINT(x, y)
                _user32.ScreenToClient(window.handle, ctypes.byref(point))
                x, y = point.x, point.y
            if message == WM_MOUSELEAVE:
                window.is_hovered = False
            elif not window.is_hovered:
                # 창을 벗어날 때 알려 달라고 해 둡니다. 그래야 웹의 hover가 풀립니다.
                track = _TRACKMOUSEEVENT(
                    ctypes.sizeof(_TRACKMOUSEEVENT), _TME_LEAVE, window.handle, 0
                )
                _user32.TrackMouseEvent(ctypes.byref(track))
                window.is_hovered = True
            if message in BUTTON_DOWN_MESSAGES:
                # 판을 끄는 동안 창 밖으로 나가도 놓치지 않게 마우스를 잡아 둡니다.
                _user32.SetCapture(window.handle)
                if _user32.GetFocus() != window.handle:
                    _user32.SetFocus(window.handle)
            elif message in BUTTON_UP_MESSAGES:
                _user32.ReleaseCapture()
            core = self._dotnet.core
            system = self._dotnet.system
            window.controller.SendMouseInput(
                system.Enum.ToObject(core.CoreWebView2MouseEventKind, mouse.kind),
                system.Enum.ToObject(core.CoreWebView2MouseEventVirtualKeys, mouse.virtual_keys),
                system.UInt32(mouse.mouse_data),
                self._dotnet.drawing.Point(x, y),
            )
            return True

        def _window_procedure_of(self, handle: int, message: int, wparam: int, lparam: int) -> int:
            window = self._by_handle.get(int(handle or 0))
            try:
                if window is not None:
                    if window.kind is WindowKind.PANEL and self._handle_panel_message(
                        window, message, wparam, lparam
                    ):
                        return 0
                    if self._forward_mouse(window, message, wparam, lparam):
                        return 0
                    if (
                        message == _WM_SETCURSOR
                        and (lparam & 0xFFFF) == _HTCLIENT
                        and window.controller is not None
                    ):
                        self._apply_cursor(window)
                        return 1
                    if (
                        message == _WM_SETFOCUS
                        and window.controller is not None
                        and self._dotnet is not None
                    ):
                        # 키보드 입력을 WebView2가 받게 합니다.
                        window.controller.MoveFocus(
                            self._dotnet.core.CoreWebView2MoveFocusReason.Programmatic
                        )
                        return 0
                    if message == _WM_CLOSE:
                        # 창을 닫는 것은 호스트 에이전트의 주문으로만 합니다(Alt+F4로 닫히지 않게).
                        return 0
            except Exception:
                logger.exception("창의 메시지를 처리하지 못했습니다")
            return int(_user32.DefWindowProcW(handle, message, wparam, lparam))

    class CompositionWindowHost:
        """WebView2를 직접 합성하는 창의 실행 고리. `WindowHost` 약속을 지킵니다."""

        def __init__(self, title: str, *, passes_clicks: bool = True) -> None:
            """
            @param title: 창의 제목
            @param passes_clicks: 프라이데이 화면에서 판 밖의 클릭을 아래 창으로 넘길지
            """
            self._title = title
            self._passes_clicks = passes_clicks

        def run(self, work: Callable[[WindowBackend], None]) -> None:
            """주 스레드에서 메시지 고리를 돌리고, 다른 스레드에서 창을 맞춥니다. `work`가 끝나면 돌아옵니다."""
            # 창의 자리를 실제 화소로 정할 수 있게 합니다. 창을 만들기 전에 해야 합니다.
            _user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(_DPI_AWARENESS_PER_MONITOR_V2))
            # WebView2와 DirectComposition은 단일 스레드 아파트에서 씁니다.
            _ole32.OleInitialize(None)
            # 이 프로세스만 쓰는 임시 사용자 폴더. 끝나면 지웁니다(예전의 private_mode와 같음).
            user_data_folder = tempfile.mkdtemp(prefix="friday-display-")
            ui = _UiThread()
            backend = _CompositionBackend(
                self._title,
                passes_clicks=self._passes_clicks,
                ui=ui,
                user_data_folder=user_data_folder,
            )
            stop_watching = threading.Event()
            try:
                try:
                    backend.start()
                except Exception:
                    logger.exception("WebView2를 준비하지 못해 표시 창을 띄울 수 없습니다")
                    return

                def work_then_stop() -> None:
                    try:
                        # 판 밖의 클릭을 넘길 때만 마우스를 살핍니다.
                        if self._passes_clicks:
                            threading.Thread(
                                target=backend.watch_cursor,
                                args=(stop_watching,),
                                name="friday-cursor-watch",
                                daemon=True,
                            ).start()
                        work(backend)
                    except Exception:
                        logger.exception("표시 창을 맞추다 멈췄습니다")
                    finally:
                        stop_watching.set()
                        ui.stop()

                threading.Thread(
                    target=work_then_stop, name="friday-display-work", daemon=True
                ).start()
                ui.loop()
            finally:
                stop_watching.set()
                try:
                    backend.close_all()
                except Exception:
                    logger.exception("표시 창을 정리하지 못했습니다")
                _ole32.OleUninitialize()
                shutil.rmtree(user_data_folder, ignore_errors=True)
