"""
@file windows_screen_grabber.py
@description 화면(HST-SCR-01) — Windows에서 창 하나나 화면의 한 자리를 찍습니다.
@module agent.screen.windows_screen_grabber

Windows에서만 씁니다. 다른 운영체제에서는 이 모듈에 구현이 없습니다(`build_screen_grabber`가 None을 내줌).
- 창 하나는 그 창에게 스스로 그리게 해서 찍습니다. 다른 창에 가려 있어도 그 창의 그림만 나옵니다.
- 화면의 한 자리는 모니터에 보이는 그대로 찍습니다.
"""

import sys

from agent.screen.ports import BYTES_PER_PIXEL, ScreenGrabber


def crop_rows(
    bgra: bytes, width: int, height: int, *, left: int, top: int, crop_width: int, crop_height: int
) -> bytes | None:
    """
    그림에서 네모 하나를 잘라 냅니다.

    @param bgra: 위에서 아래로 적힌 그림의 바이트(화소마다 4바이트)
    @param width: 그림의 너비
    @param height: 그림의 높이
    @param left: 잘라 낼 자리의 왼쪽 끝
    @param top: 잘라 낼 자리의 위쪽 끝
    @param crop_width: 잘라 낼 너비
    @param crop_height: 잘라 낼 높이
    @returns: 잘라 낸 그림의 바이트. 자리가 그림 밖으로 나가면 None
    """
    fits_x = left >= 0 and crop_width >= 1 and left + crop_width <= width
    fits_y = top >= 0 and crop_height >= 1 and top + crop_height <= height
    if not fits_x or not fits_y:
        return None
    if (left, top, crop_width, crop_height) == (0, 0, width, height):
        return bgra
    stride = width * BYTES_PER_PIXEL
    rows = []
    for row in range(top, top + crop_height):
        start = row * stride + left * BYTES_PER_PIXEL
        rows.append(bgra[start : start + crop_width * BYTES_PER_PIXEL])
    return b"".join(rows)


def build_screen_grabber() -> ScreenGrabber | None:
    """
    이 운영체제에서 화면을 찍는 구현을 만듭니다.

    @returns: Windows면 구현, 그 밖이면 None(화면을 찍으라는 명령을 받지 않음)
    """
    # 운영체제를 가르는 갈래는 둘 다 적어야 타입 검사가 양쪽 운영체제에서 통과합니다.
    if sys.platform == "win32":
        return WindowsScreenGrabber()
    else:
        return None


if sys.platform == "win32":
    import ctypes
    from ctypes import wintypes

    from agent.screen.ports import RawImage, Surface
    from shared.protocol.host_control import ScreenRect

    _GW_OWNER = 4
    _GWL_EXSTYLE = -20
    # 클릭을 아래 창으로 넘기는 창의 확장 성질.
    _WS_EX_TRANSPARENT = 0x00000020
    _DWMWA_CLOAKED = 14
    _DWMWA_EXTENDED_FRAME_BOUNDS = 9
    _MONITORINFOF_PRIMARY = 1
    _DPI_AWARENESS_PER_MONITOR_V2 = -4
    # 창이 걸친 모니터가 없으면 가장 가까운 모니터를 고르고, 그 모니터의 실제 배율(DPI)을 읽습니다.
    _MONITOR_DEFAULT_TO_NEAREST = 2
    _MDT_EFFECTIVE_DPI = 0
    # 창에게 스스로 그리게 할 때, 그래픽 카드로 그리는 내용(브라우저 등)까지 담게 하는 값.
    _PW_RENDERFULLCONTENT = 0x00000002
    _SRCCOPY = 0x00CC0020
    _CAPTUREBLT = 0x40000000
    _BI_RGB = 0
    _DIB_RGB_COLORS = 0
    _BITS_PER_PIXEL = 32

    class _BitmapInfoHeader(ctypes.Structure):
        _fields_ = (
            ("biSize", wintypes.DWORD),
            ("biWidth", wintypes.LONG),
            ("biHeight", wintypes.LONG),
            ("biPlanes", wintypes.WORD),
            ("biBitCount", wintypes.WORD),
            ("biCompression", wintypes.DWORD),
            ("biSizeImage", wintypes.DWORD),
            ("biXPelsPerMeter", wintypes.LONG),
            ("biYPelsPerMeter", wintypes.LONG),
            ("biClrUsed", wintypes.DWORD),
            ("biClrImportant", wintypes.DWORD),
        )

    class _MonitorInfo(ctypes.Structure):
        _fields_ = (
            ("cbSize", wintypes.DWORD),
            ("rcMonitor", wintypes.RECT),
            ("rcWork", wintypes.RECT),
            ("dwFlags", wintypes.DWORD),
        )

    _user32 = ctypes.WinDLL("user32", use_last_error=True)
    _gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
    _dwmapi = ctypes.WinDLL("dwmapi", use_last_error=True)
    _shcore = ctypes.WinDLL("shcore", use_last_error=True)
    _EnumWindowsProc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    _EnumMonitorsProc = ctypes.WINFUNCTYPE(
        wintypes.BOOL,
        wintypes.HMONITOR,
        wintypes.HDC,
        ctypes.POINTER(wintypes.RECT),
        wintypes.LPARAM,
    )

    # 64비트에서 식별 값이 잘리지 않게 인자와 결과의 형을 적어 둡니다.
    _user32.EnumWindows.argtypes = [_EnumWindowsProc, wintypes.LPARAM]
    _user32.EnumWindows.restype = wintypes.BOOL
    _user32.IsWindowVisible.argtypes = [wintypes.HWND]
    _user32.IsWindowVisible.restype = wintypes.BOOL
    _user32.IsIconic.argtypes = [wintypes.HWND]
    _user32.IsIconic.restype = wintypes.BOOL
    _user32.GetWindow.argtypes = [wintypes.HWND, wintypes.UINT]
    _user32.GetWindow.restype = wintypes.HWND
    _user32.GetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int]
    _user32.GetWindowLongPtrW.restype = ctypes.c_ssize_t
    _user32.GetWindowTextLengthW.argtypes = [wintypes.HWND]
    _user32.GetWindowTextLengthW.restype = ctypes.c_int
    _user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    _user32.GetWindowTextW.restype = ctypes.c_int
    _user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    _user32.GetWindowThreadProcessId.restype = wintypes.DWORD
    _user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
    _user32.GetWindowRect.restype = wintypes.BOOL
    _user32.GetDC.argtypes = [wintypes.HWND]
    _user32.GetDC.restype = wintypes.HDC
    _user32.GetWindowDC.argtypes = [wintypes.HWND]
    _user32.GetWindowDC.restype = wintypes.HDC
    _user32.ReleaseDC.argtypes = [wintypes.HWND, wintypes.HDC]
    _user32.ReleaseDC.restype = ctypes.c_int
    _user32.PrintWindow.argtypes = [wintypes.HWND, wintypes.HDC, wintypes.UINT]
    _user32.PrintWindow.restype = wintypes.BOOL
    _user32.EnumDisplayMonitors.argtypes = [
        wintypes.HDC,
        ctypes.POINTER(wintypes.RECT),
        _EnumMonitorsProc,
        wintypes.LPARAM,
    ]
    _user32.EnumDisplayMonitors.restype = wintypes.BOOL
    _user32.GetMonitorInfoW.argtypes = [wintypes.HMONITOR, ctypes.POINTER(_MonitorInfo)]
    _user32.GetMonitorInfoW.restype = wintypes.BOOL
    _user32.SetProcessDpiAwarenessContext.argtypes = [ctypes.c_void_p]
    _user32.SetProcessDpiAwarenessContext.restype = wintypes.BOOL
    _user32.GetDpiForWindow.argtypes = [wintypes.HWND]
    _user32.GetDpiForWindow.restype = wintypes.UINT
    _user32.MonitorFromWindow.argtypes = [wintypes.HWND, wintypes.DWORD]
    _user32.MonitorFromWindow.restype = wintypes.HMONITOR
    _shcore.GetDpiForMonitor.argtypes = [
        wintypes.HMONITOR,
        ctypes.c_int,
        ctypes.POINTER(wintypes.UINT),
        ctypes.POINTER(wintypes.UINT),
    ]
    _shcore.GetDpiForMonitor.restype = ctypes.c_long
    _dwmapi.DwmGetWindowAttribute.argtypes = [
        wintypes.HWND,
        wintypes.DWORD,
        ctypes.c_void_p,
        wintypes.DWORD,
    ]
    _dwmapi.DwmGetWindowAttribute.restype = ctypes.c_long
    _gdi32.CreateCompatibleDC.argtypes = [wintypes.HDC]
    _gdi32.CreateCompatibleDC.restype = wintypes.HDC
    _gdi32.CreateCompatibleBitmap.argtypes = [wintypes.HDC, ctypes.c_int, ctypes.c_int]
    _gdi32.CreateCompatibleBitmap.restype = wintypes.HBITMAP
    _gdi32.SelectObject.argtypes = [wintypes.HDC, wintypes.HGDIOBJ]
    _gdi32.SelectObject.restype = wintypes.HGDIOBJ
    _gdi32.DeleteObject.argtypes = [wintypes.HGDIOBJ]
    _gdi32.DeleteObject.restype = wintypes.BOOL
    _gdi32.DeleteDC.argtypes = [wintypes.HDC]
    _gdi32.DeleteDC.restype = wintypes.BOOL
    _gdi32.BitBlt.argtypes = [
        wintypes.HDC,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        wintypes.HDC,
        ctypes.c_int,
        ctypes.c_int,
        wintypes.DWORD,
    ]
    _gdi32.BitBlt.restype = wintypes.BOOL
    _gdi32.GetDIBits.argtypes = [
        wintypes.HDC,
        wintypes.HBITMAP,
        wintypes.UINT,
        wintypes.UINT,
        ctypes.c_void_p,
        ctypes.POINTER(_BitmapInfoHeader),
        wintypes.UINT,
    ]
    _gdi32.GetDIBits.restype = ctypes.c_int

    def _to_screen_rect(rect: wintypes.RECT) -> ScreenRect:
        return ScreenRect(
            left=rect.left,
            top=rect.top,
            width=max(0, rect.right - rect.left),
            height=max(0, rect.bottom - rect.top),
        )

    def _outer_rect(handle: int) -> wintypes.RECT | None:
        """보이지 않는 테두리까지 넣은 창의 자리를 읽습니다."""
        rect = wintypes.RECT()
        if not _user32.GetWindowRect(handle, ctypes.byref(rect)):
            return None
        return rect

    def _draws_at_another_scale(handle: int) -> bool:
        """
        창이 놓인 모니터와 다른 배율로 그리는지 봅니다.

        시스템 배율만 아는 프로그램(카카오톡 같은 것)은 배율이 다른 모니터에서 Windows가 그림을 늘리거나 줄여
        보여 줍니다. 그런 창에 스스로 그리게 하면 자기 배율로 그려, 화면 위 크기의 비트맵에는 일부만 담깁니다
        (150%로 그린 창을 100% 모니터에서 찍으면 왼쪽 위 3분의 2만 담김). 알 수 없으면 같다고 봅니다.
        """
        window_dpi = _user32.GetDpiForWindow(handle)
        monitor = _user32.MonitorFromWindow(handle, _MONITOR_DEFAULT_TO_NEAREST)
        if not window_dpi or not monitor:
            return False
        x_dpi, y_dpi = wintypes.UINT(), wintypes.UINT()
        result = _shcore.GetDpiForMonitor(
            monitor, _MDT_EFFECTIVE_DPI, ctypes.byref(x_dpi), ctypes.byref(y_dpi)
        )
        return result == 0 and int(window_dpi) != x_dpi.value

    def _visible_rect(handle: int) -> wintypes.RECT | None:
        """눈에 보이는 테두리의 자리를 읽습니다. 알 수 없으면 창의 자리 그대로입니다."""
        rect = wintypes.RECT()
        result = _dwmapi.DwmGetWindowAttribute(
            handle, _DWMWA_EXTENDED_FRAME_BOUNDS, ctypes.byref(rect), ctypes.sizeof(rect)
        )
        return rect if result == 0 else _outer_rect(handle)

    def _is_cloaked(handle: int) -> bool:
        """다른 가상 데스크톱에 있거나 숨겨진 스토어 앱의 창인지 봅니다."""
        cloaked = wintypes.DWORD(0)
        result = _dwmapi.DwmGetWindowAttribute(
            handle, _DWMWA_CLOAKED, ctypes.byref(cloaked), ctypes.sizeof(cloaked)
        )
        return result == 0 and cloaked.value != 0

    def _title(handle: int) -> str:
        length = _user32.GetWindowTextLengthW(handle)
        if length <= 0:
            return ""
        buffer = ctypes.create_unicode_buffer(length + 1)
        _user32.GetWindowTextW(handle, buffer, length + 1)
        return buffer.value

    def _read_bits(device: int, bitmap: int, width: int, height: int) -> bytes:
        """비트맵의 내용을 위에서 아래로, 화소마다 4바이트로 읽습니다."""
        header = _BitmapInfoHeader()
        header.biSize = ctypes.sizeof(_BitmapInfoHeader)
        header.biWidth = width
        # 높이를 음수로 적으면 위에서 아래로 읽습니다.
        header.biHeight = -height
        header.biPlanes = 1
        header.biBitCount = _BITS_PER_PIXEL
        header.biCompression = _BI_RGB
        buffer = ctypes.create_string_buffer(width * height * BYTES_PER_PIXEL)
        lines = _gdi32.GetDIBits(
            device, bitmap, 0, height, buffer, ctypes.byref(header), _DIB_RGB_COLORS
        )
        if lines != height:
            raise ctypes.WinError(ctypes.get_last_error())
        return buffer.raw

    class WindowsScreenGrabber:
        """Windows의 화면을 찍는 구현."""

        def __init__(self) -> None:
            # 배율이 다른 모니터에서도 실제 화소로 자리를 주고받게 합니다. 이미 정해져 있으면 그대로 둡니다.
            _user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(_DPI_AWARENESS_PER_MONITOR_V2))

        def surfaces(self) -> list[Surface]:
            """보이는 최상위 창을 앞에 있는 것부터 모읍니다. 메뉴와 팝업, 작업 표시줄도 들어갑니다."""
            found: list[Surface] = []

            def visit(handle: int, _extra: int) -> bool:
                is_shown = bool(_user32.IsWindowVisible(handle)) and not _user32.IsIconic(handle)
                if not is_shown or _is_cloaked(handle):
                    return True
                visible = _visible_rect(handle)
                if visible is None:
                    return True
                rect = _to_screen_rect(visible)
                if rect.width < 1 or rect.height < 1:
                    return True
                pid = wintypes.DWORD(0)
                _user32.GetWindowThreadProcessId(handle, ctypes.byref(pid))
                owner = _user32.GetWindow(handle, _GW_OWNER)
                ex_style = _user32.GetWindowLongPtrW(handle, _GWL_EXSTYLE)
                found.append(
                    Surface(
                        handle=int(handle),
                        pid=pid.value,
                        rect=rect,
                        title=_title(handle),
                        owner=int(owner) if owner else None,
                        passes_clicks=bool(ex_style & _WS_EX_TRANSPARENT),
                    )
                )
                return True

            _user32.EnumWindows(_EnumWindowsProc(visit), 0)
            return found

        def monitors(self) -> list[ScreenRect]:
            """모니터마다 화면 전체의 자리를 모읍니다. 주 모니터가 먼저입니다."""
            primary: list[ScreenRect] = []
            others: list[ScreenRect] = []

            def visit(monitor: int, _device: int, _rect: object, _extra: int) -> bool:
                info = _MonitorInfo()
                info.cbSize = ctypes.sizeof(_MonitorInfo)
                if not _user32.GetMonitorInfoW(monitor, ctypes.byref(info)):
                    return True
                area = _to_screen_rect(info.rcMonitor)
                is_primary = bool(info.dwFlags & _MONITORINFOF_PRIMARY)
                (primary if is_primary else others).append(area)
                return True

            _user32.EnumDisplayMonitors(None, None, _EnumMonitorsProc(visit), 0)
            return primary + others

        def grab_window(self, surface: Surface) -> RawImage | None:
            """창에게 스스로 그리게 해서 찍고, 눈에 보이는 테두리만 잘라 냅니다."""
            # 모니터와 다른 배율로 그리는 창은 따로 찍지 않습니다. 모니터에 보이는 그대로 찍게 합니다.
            if _draws_at_another_scale(surface.handle):
                return None
            outer = _outer_rect(surface.handle)
            if outer is None:
                return None
            width, height = outer.right - outer.left, outer.bottom - outer.top
            if width < 1 or height < 1:
                return None

            # 1) 창과 같은 크기의 비트맵에 창을 그리게 합니다.
            window_dc = _user32.GetWindowDC(surface.handle)
            if not window_dc:
                return None
            memory_dc = _gdi32.CreateCompatibleDC(window_dc)
            bitmap = _gdi32.CreateCompatibleBitmap(window_dc, width, height)
            try:
                previous = _gdi32.SelectObject(memory_dc, bitmap)
                is_drawn = bool(
                    _user32.PrintWindow(surface.handle, memory_dc, _PW_RENDERFULLCONTENT)
                )
                _gdi32.SelectObject(memory_dc, previous)
                if not is_drawn:
                    return None
                bits = _read_bits(memory_dc, bitmap, width, height)
            except OSError:
                return None
            finally:
                _gdi32.DeleteObject(bitmap)
                _gdi32.DeleteDC(memory_dc)
                _user32.ReleaseDC(surface.handle, window_dc)

            # 2) 보이지 않는 테두리를 잘라 냅니다.
            cropped = crop_rows(
                bits,
                width,
                height,
                left=surface.rect.left - outer.left,
                top=surface.rect.top - outer.top,
                crop_width=surface.rect.width,
                crop_height=surface.rect.height,
            )
            if cropped is None:
                return None
            return RawImage(width=surface.rect.width, height=surface.rect.height, bgra=cropped)

        def grab_area(self, rect: ScreenRect) -> RawImage:
            """화면의 한 자리를 모니터에 보이는 그대로 찍습니다."""
            screen_dc = _user32.GetDC(None)
            if not screen_dc:
                raise ctypes.WinError(ctypes.get_last_error())
            memory_dc = _gdi32.CreateCompatibleDC(screen_dc)
            bitmap = _gdi32.CreateCompatibleBitmap(screen_dc, rect.width, rect.height)
            try:
                previous = _gdi32.SelectObject(memory_dc, bitmap)
                is_copied = bool(
                    _gdi32.BitBlt(
                        memory_dc,
                        0,
                        0,
                        rect.width,
                        rect.height,
                        screen_dc,
                        rect.left,
                        rect.top,
                        _SRCCOPY | _CAPTUREBLT,
                    )
                )
                _gdi32.SelectObject(memory_dc, previous)
                if not is_copied:
                    raise ctypes.WinError(ctypes.get_last_error())
                bits = _read_bits(memory_dc, bitmap, rect.width, rect.height)
            finally:
                _gdi32.DeleteObject(bitmap)
                _gdi32.DeleteDC(memory_dc)
                _user32.ReleaseDC(None, screen_dc)
            return RawImage(width=rect.width, height=rect.height, bgra=bits)
