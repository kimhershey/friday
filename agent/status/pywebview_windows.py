"""
@file pywebview_windows.py
@description 표시 창 관리(HST-STAT-04) — Windows에서 WebView2 창(pywebview)으로 프라이데이 화면과 상태 표시 화면을 띄웁니다.
@module agent.status.pywebview_windows

Windows에서만 씁니다. 다른 운영체제에서는 이 모듈에 구현이 없습니다(`build_window_host`가 None을 내줌).

- 프라이데이 화면(EU-13): 테두리 없는 투명한 창. 판, 기능 창, 단추가 놓인 자리에서만 입력을 받고, 그 밖의 클릭은
  아래 창으로 넘깁니다(UI-15). 아래 창을 눌러도 판이 가려지지 않게 늘 위에 둡니다. 화면(웹)이 입력을 받는 자리를
  알리고, 이 모듈이 마우스의 자리를 살펴 창의 성질을 바꿉니다. 이 기능을 끄면 창 전체가 입력을 받고 늘 위에 두지 않습니다.
- 상태 표시 화면(EU-15): 테두리 없는 투명한 창. 늘 위에 있고, 클릭과 키 입력을 아래 창으로 넘기고,
  포커스를 가져가지 않고, 작업 표시줄에 나오지 않고, 화면 캡처에 찍히지 않습니다(UI-10).
- 창의 자리는 실제 화소로 직접 정합니다. 배율이 다른 모니터가 섞여도 호스트 에이전트가 읽은 자리와 맞습니다.
pywebview는 주 스레드에서 실행 고리를 돌리므로, 창을 맞추는 일은 다른 스레드에서 합니다.
"""

import sys

from agent.status.window_backend import WindowHost


def build_window_host(title: str, *, passes_clicks: bool = True) -> WindowHost | None:
    """
    이 운영체제에서 창을 그리는 도구를 만듭니다.

    @param title: 창의 제목. 화면을 찍을 때 프라이데이의 창을 알아보는 데 씁니다.
    @param passes_clicks: 프라이데이 화면에서 판 밖의 클릭을 아래 창으로 넘길지(UI-15)
    @returns: Windows면 구현, 그 밖이면 None(창을 띄우지 않음)
    """
    # 운영체제를 가르는 갈래는 둘 다 적어야 타입 검사가 양쪽 운영체제에서 통과합니다.
    if sys.platform == "win32":
        return PywebviewWindowHost(title, passes_clicks=passes_clicks)
    else:
        return None


if sys.platform == "win32":
    import ctypes
    import logging
    import threading
    from collections.abc import Callable
    from ctypes import wintypes
    from typing import Any

    import webview

    from agent.status.display_messages import WindowOrder
    from agent.status.ports import WindowKind
    from agent.status.solid_regions import GateBoard, InputGate, parse_solid_report
    from agent.status.window_backend import WindowBackend

    logger = logging.getLogger(__name__)

    # WebView2로 그릴 때의 pywebview 렌더러 이름. 이것이 아니면 투명한 창을 만들 수 없습니다.
    _WEBVIEW2_RENDERER = "edgechromium"
    # 창이 만들어지기를 기다리는 시간(초).
    _CREATE_WAIT_SECONDS = 15.0
    # 마우스의 자리를 살피는 간격(초). 판 위로 올라온 뒤 이 안에 입력을 받기 시작합니다.
    _CURSOR_WATCH_SECONDS = 0.03
    # 마우스 단추의 가상 키: 왼쪽, 오른쪽, 가운데.
    _MOUSE_BUTTON_KEYS = (0x01, 0x02, 0x04)
    _KEY_IS_DOWN = 0x8000

    _GWL_EXSTYLE = -20
    _WS_EX_TRANSPARENT = 0x00000020
    _WS_EX_TOOLWINDOW = 0x00000080
    _WS_EX_LAYERED = 0x00080000
    _WS_EX_NOACTIVATE = 0x08000000
    _LWA_ALPHA = 0x00000002
    _OPAQUE = 255
    _HWND_TOP = 0
    _HWND_TOPMOST = -1
    _SWP_NOZORDER = 0x0004
    _SWP_NOACTIVATE = 0x0010
    _SW_HIDE = 0
    _SW_SHOWNOACTIVATE = 4
    # 화면 캡처와 녹화에서 이 창을 뺍니다(Windows 10 2004부터).
    _WDA_NONE = 0x00000000
    _WDA_EXCLUDEFROMCAPTURE = 0x00000011
    _DPI_AWARENESS_PER_MONITOR_V2 = -4
    # 창을 띄운 채로 화면에 그리지 않게 합니다(Windows 8부터).
    _DWMWA_CLOAK = 13

    _user32 = ctypes.WinDLL("user32", use_last_error=True)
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

    _dwmapi = ctypes.WinDLL("dwmapi")
    _dwmapi.DwmSetWindowAttribute.argtypes = [
        wintypes.HWND,
        wintypes.DWORD,
        ctypes.c_void_p,
        wintypes.DWORD,
    ]
    _dwmapi.DwmSetWindowAttribute.restype = ctypes.c_long

    def _set_cloaked(handle: int, is_cloaked: bool) -> None:
        """창을 화면에 그리지 않게 하거나 다시 그리게 합니다. 창이 떠 있는지는 바꾸지 않습니다."""
        value = wintypes.BOOL(is_cloaked)
        _dwmapi.DwmSetWindowAttribute(
            handle, _DWMWA_CLOAK, ctypes.byref(value), ctypes.sizeof(value)
        )

    def _takes_input(kind: WindowKind) -> bool:
        """입력을 받는 창인지. 프라이데이 화면과 보조 모니터의 화면이 받습니다."""
        return kind in (WindowKind.SCREEN, WindowKind.SIDE)

    def _pass_input_through(handle: int) -> None:
        """창이 클릭과 키 입력을 아래 창으로 넘기고, 포커스를 가져가지 않고, 작업 표시줄에 나오지 않게 합니다."""
        style = _user32.GetWindowLongPtrW(handle, _GWL_EXSTYLE)
        style |= _WS_EX_LAYERED | _WS_EX_TRANSPARENT | _WS_EX_NOACTIVATE | _WS_EX_TOOLWINDOW
        _user32.SetWindowLongPtrW(handle, _GWL_EXSTYLE, style)
        # 겹쳐 그리는 창은 불투명도를 정해 줘야 그려집니다. 화면이 스스로 투명하게 그리므로 창은 불투명하게 둡니다.
        _user32.SetLayeredWindowAttributes(handle, 0, _OPAQUE, _LWA_ALPHA)

    def _make_layered(handle: int) -> None:
        """창을 겹쳐 그리는 창으로 바꿉니다. 겹쳐 그리는 창이어야 클릭을 다른 프로그램의 창으로 넘길 수 있습니다."""
        style = _user32.GetWindowLongPtrW(handle, _GWL_EXSTYLE)
        _user32.SetWindowLongPtrW(handle, _GWL_EXSTYLE, style | _WS_EX_LAYERED)
        _user32.SetLayeredWindowAttributes(handle, 0, _OPAQUE, _LWA_ALPHA)

    def _set_click_through(handle: int, is_passing: bool) -> None:
        """창이 클릭을 아래 창으로 넘기게 하거나, 다시 받게 합니다."""
        style = _user32.GetWindowLongPtrW(handle, _GWL_EXSTYLE)
        wanted = style | _WS_EX_TRANSPARENT if is_passing else style & ~_WS_EX_TRANSPARENT
        if wanted != style:
            _user32.SetWindowLongPtrW(handle, _GWL_EXSTYLE, wanted)

    def _is_mouse_button_down() -> bool:
        """마우스 단추가 하나라도 눌려 있는지 봅니다."""
        return any(_user32.GetAsyncKeyState(key) & _KEY_IS_DOWN for key in _MOUSE_BUTTON_KEYS)

    class _SolidRegionApi:
        """
        화면(웹)이 입력을 받는 자리를 알릴 때 부르는 함수(`window.pywebview.api.set_solid_regions`).

        pywebview는 밑줄로 시작하지 않는 것을 모두 화면에 내놓으므로, 내놓을 함수 말고는 밑줄로 시작하게 둡니다.
        """

        def __init__(self, gate: InputGate) -> None:
            self._gate = gate

        def set_solid_regions(self, payload: object) -> bool:
            """
            입력을 받는 자리를 받아 둡니다.

            @param payload: `{"scale": 배율, "rects": [[왼쪽, 위, 너비, 높이], ...]}`
            @returns: 받아들였으면 True, 모양이 달라 버렸으면 False
            """
            rects = parse_solid_report(payload)
            if rects is None:
                return False
            self._gate.report(rects)
            return True

    class _PywebviewBackend:
        """pywebview의 창으로 `WindowBackend` 약속을 지킵니다."""

        def __init__(self, title: str, *, passes_clicks: bool) -> None:
            self._title = title
            self._passes_clicks = passes_clicks
            self._windows: dict[str, Any] = {}
            self._kinds: dict[str, WindowKind] = {}
            self._visible: dict[str, bool] = {}
            self._places: dict[str, WindowOrder] = {}
            # 판 밖의 클릭을 넘기는 창마다의 입력 가림. 마우스를 살피는 스레드와 함께 씁니다.
            self._gates = GateBoard()

        def _is_gated(self, kind: WindowKind) -> bool:
            """판 밖의 클릭을 아래 창으로 넘기는 창인지. 입력을 받는 창이고, 그 기능을 켰을 때입니다."""
            return self._passes_clicks and _takes_input(kind)

        def _stays_on_top(self, kind: WindowKind) -> bool:
            """늘 위에 두는 창인지. 막과 마크의 창, 그리고 판 밖의 클릭을 넘기는 프라이데이 화면입니다."""
            return not _takes_input(kind) or self._is_gated(kind)

        def create(self, order: WindowOrder, *, is_capture_excluded: bool) -> None:
            """창을 감춘 채로 만들고 주소를 엽니다."""
            takes_input = _takes_input(order.kind)
            # 판 밖의 클릭을 넘기는 창에는 화면이 입력을 받는 자리를 알릴 함수를 내놓습니다.
            gate = InputGate() if self._is_gated(order.kind) else None
            window = webview.create_window(
                self._title,
                url=order.url,
                width=order.width,
                height=order.height,
                hidden=True,
                frameless=True,
                easy_drag=False,
                shadow=False,
                focus=takes_input,
                on_top=self._stays_on_top(order.kind),
                transparent=True,
                min_size=(1, 1),
                js_api=_SolidRegionApi(gate) if gate is not None else None,
            )
            if window is None or not window.events.before_show.wait(_CREATE_WAIT_SECONDS):
                raise RuntimeError("창을 만들지 못했습니다")
            self._windows[order.key] = window
            self._kinds[order.key] = order.kind
            self._visible[order.key] = False
            # pywebview가 창을 만드는 일을 마칠 때까지 기다립니다. 창을 감추는 일은 그 일 뒤에 차례가 옵니다.
            # 그 전에 창의 성질을 바꾸면 pywebview가 창을 감추며 되돌려 놓습니다.
            window.hide()

            # pywebview는 투명한 창을 주소를 열기 시작할 때 띄웁니다. 다 열릴 때까지는 화면에 그리지 않게 해 두고,
            # 다 열리면 보여야 하는 대로 되돌립니다. 음성 모드로 시작하는 PC에서 화면이 잠깐 비치지 않게 합니다.
            handle = self._handle(order.key)
            _set_cloaked(handle, True)
            key = order.key
            window.events.loaded += lambda: self._restore_visibility(key)

            # 막과 마크의 창은 입력을 넘기고, 화면 캡처에서 뺍니다.
            if not takes_input:
                _pass_input_through(handle)
                if is_capture_excluded:
                    _user32.SetWindowDisplayAffinity(handle, _WDA_EXCLUDEFROMCAPTURE)
            # 프라이데이 화면은 입력을 받는 채로 시작하고, 마우스가 판 밖에 있을 때만 클릭을 넘깁니다.
            if gate is not None:
                _make_layered(handle)
                self._gates.add(order.key, gate)
            self.place(order)

        def place(self, order: WindowOrder) -> None:
            """창을 주문의 자리와 크기로 옮깁니다. 실제 화소로 정합니다."""
            self._places[order.key] = order
            self._gates.set_place(order.key, order.left, order.top)
            stays_on_top = self._stays_on_top(self._kinds[order.key])
            # 늘 위에 두는 창이 아니면 순서를 건드리지 않습니다.
            after = _HWND_TOPMOST if stays_on_top else _HWND_TOP
            flags = _SWP_NOACTIVATE | (0 if stays_on_top else _SWP_NOZORDER)
            _user32.SetWindowPos(
                self._handle(order.key),
                after,
                order.left,
                order.top,
                order.width,
                order.height,
                flags,
            )

        def set_visible(self, key: str, is_visible: bool) -> None:
            """창을 띄우거나 감춥니다. 막과 마크의 창은 포커스를 가져가지 않고 띄웁니다."""
            self._visible[key] = is_visible
            self._gates.set_visible(key, is_visible)
            # 띄우라고 한 창은 주소가 다 열리기 전이라도 화면에 그립니다.
            if is_visible:
                _set_cloaked(self._handle(key), False)
            if _takes_input(self._kinds[key]):
                window = self._windows[key]
                if is_visible:
                    window.show()
                else:
                    window.hide()
                return
            command = _SW_SHOWNOACTIVATE if is_visible else _SW_HIDE
            _user32.ShowWindow(self._handle(key), command)

        def set_capture_excluded(self, key: str, is_excluded: bool) -> None:
            """이미 만든 막과 마크의 창을 화면 캡처에서 빼거나 다시 넣습니다. 입력을 받는 창은 그대로 둡니다."""
            if _takes_input(self._kinds[key]):
                return
            affinity = _WDA_EXCLUDEFROMCAPTURE if is_excluded else _WDA_NONE
            _user32.SetWindowDisplayAffinity(self._handle(key), affinity)

        def destroy(self, key: str) -> None:
            """창을 닫습니다."""
            window = self._windows.pop(key, None)
            self._kinds.pop(key, None)
            self._visible.pop(key, None)
            self._places.pop(key, None)
            self._gates.remove(key)
            if window is not None:
                window.destroy()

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
                    for key, takes_input in changes:
                        window = self._windows.get(key)
                        if window is not None:
                            _set_click_through(self._handle(key), not takes_input)
                except Exception:
                    # 창이 닫히는 순간과 겹칠 수 있습니다. 다음 차례에 다시 봅니다.
                    logger.exception("마우스의 자리를 살피지 못했습니다")

        def _handle(self, key: str) -> int:
            """창의 식별 값을 읽습니다."""
            return int(self._windows[key].native.Handle.ToInt64())

        def _restore_visibility(self, key: str) -> None:
            """주소가 다 열린 뒤, 창을 보여야 하는 대로 되돌리고 자리를 다시 맞춥니다."""
            if key not in self._windows:
                return
            try:
                # 감춰 두어야 하는 창이면 다시 감춘 뒤에 화면에 그리게 풉니다.
                if not self._visible.get(key, False):
                    self.set_visible(key, False)
                _set_cloaked(self._handle(key), False)
                # pywebview가 여는 동안 창의 크기를 배율에 맞춰 바꿨을 수 있어 자리를 다시 정합니다.
                place = self._places.get(key)
                if place is not None:
                    self.place(place)
            except Exception:
                logger.exception("창을 되돌리지 못했습니다: %s", key)

    class PywebviewWindowHost:
        """pywebview의 실행 고리. `WindowHost` 약속을 지킵니다."""

        def __init__(self, title: str, *, passes_clicks: bool = True) -> None:
            """
            @param title: 창의 제목
            @param passes_clicks: 프라이데이 화면에서 판 밖의 클릭을 아래 창으로 넘길지
            """
            self._title = title
            self._passes_clicks = passes_clicks

        def run(self, work: Callable[[WindowBackend], None]) -> None:
            """주 스레드에서 실행 고리를 돌리고, 다른 스레드에서 창을 맞춥니다."""
            # 창의 자리를 실제 화소로 정할 수 있게 합니다. pywebview가 배율 인식을 정하기 전에 해야 합니다.
            _user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(_DPI_AWARENESS_PER_MONITOR_V2))
            backend = _PywebviewBackend(self._title, passes_clicks=self._passes_clicks)
            stop_watching = threading.Event()
            # 실행 고리는 창이 하나는 있어야 돕니다. 보이지 않는 창 하나를 끝까지 둡니다.
            anchor = webview.create_window(
                f"{self._title} display", html="<html></html>", hidden=True, focus=False
            )

            def work_then_stop() -> None:
                try:
                    if webview.renderer != _WEBVIEW2_RENDERER:
                        logger.error("WebView2 런타임을 찾지 못해 표시 창을 띄울 수 없습니다")
                        return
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
                    # 보이지 않는 창을 닫으면 실행 고리가 끝납니다.
                    if anchor is not None:
                        anchor.destroy()

            webview.start(work_then_stop, private_mode=True)
