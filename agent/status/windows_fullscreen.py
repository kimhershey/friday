"""
@file windows_fullscreen.py
@description 전체 화면 프로그램 감지(HST-STAT-06) — Windows에 화면을 독점하는 프로그램이 앞에 있는지 묻습니다.
@module agent.status.windows_fullscreen

Windows에서만 씁니다. 다른 운영체제에서는 이 모듈에 구현이 없습니다(`build_fullscreen_probe`가 None을 내줌).

Windows가 알림을 띄워도 되는지 정할 때 쓰는 상태를 읽습니다. 게임이나 영상처럼 화면 전체를 쓰는
프로그램이 앞에 있거나 발표 중이면 "바쁨"으로 봅니다. 이때는 막과 마크를 띄우지 않습니다(UI-10).

Windows는 늘 위에 있는 창이 모니터를 덮기만 해도 "전체 화면 프로그램이 앞에 있음"이라고 알립니다. 프라이데이의
막도 그런 창이라, 막을 띄우면 바쁨으로 보여 막을 감추고, 감추면 다시 띄우기를 되풀이하며 깜빡입니다.
그래서 그 값을 받으면 맨 앞의 창이 프라이데이의 창이 아닌, 모니터 전체를 덮은 창인지 직접 확인합니다.
"""

import sys

from agent.status.ports import FullscreenProbe
from agent.status.window_backend import DISPLAY_WINDOW_CLASS

# Windows가 알려 주는 상태 가운데 화면을 독점하는 것으로 보는 값:
# 전체 화면 프로그램이 앞에 있음(2), Direct3D 전체 화면(3), 발표 모드(4).
BUSY_STATES: frozenset[int] = frozenset({2, 3, 4})
# 전체 화면 프로그램이 앞에 있음. 늘 위에 있는 다른 창 때문일 수도 있어 맨 앞의 창을 다시 봅니다.
FULLSCREEN_APP_STATE = 2

# 맨 앞에 있어도 화면을 독점하는 프로그램으로 보지 않는 창의 종류: 프라이데이의 표시 창, 바탕 화면, 작업 표시줄.
_IGNORED_CLASSES: frozenset[str] = frozenset(
    {DISPLAY_WINDOW_CLASS, "Progman", "WorkerW", "Shell_TrayWnd"}
)

# 창과 모니터의 자리: 왼쪽, 위, 오른쪽, 아래(화소).
type Edges = tuple[int, int, int, int]


def is_busy_state(state: int, *, is_foreground_fullscreen: bool = True) -> bool:
    """
    Windows가 알려 준 상태가 화면을 독점하는 프로그램이 있다는 뜻인지 봅니다.

    @param state: `SHQueryUserNotificationState`가 알려 준 값
    @param is_foreground_fullscreen: 맨 앞의 창이 프라이데이의 창이 아니고 모니터 전체를 덮었는지
    @returns: 화면을 독점하는 프로그램이 앞에 있으면 True
    """
    if state == FULLSCREEN_APP_STATE:
        return is_foreground_fullscreen
    return state in BUSY_STATES


def is_fullscreen_window(class_name: str, window: Edges, monitor: Edges) -> bool:
    """
    맨 앞의 창이 화면을 독점하는 프로그램의 창인지 봅니다.

    @param class_name: 창 종류의 이름
    @param window: 창의 자리
    @param monitor: 창이 놓인 모니터의 자리
    @returns: 프라이데이의 창이나 바탕 화면이 아니고 모니터 전체를 덮었으면 True
    """
    if class_name in _IGNORED_CLASSES:
        return False
    left, top, right, bottom = window
    monitor_left, monitor_top, monitor_right, monitor_bottom = monitor
    return (
        left <= monitor_left
        and top <= monitor_top
        and right >= monitor_right
        and bottom >= monitor_bottom
    )


def build_fullscreen_probe() -> FullscreenProbe | None:
    """
    이 운영체제에서 화면을 독점하는 프로그램을 알아보는 구현을 만듭니다.

    @returns: Windows면 구현, 그 밖이면 None(늘 없는 것으로 봄)
    """
    # 운영체제를 가르는 갈래는 둘 다 적어야 타입 검사가 양쪽 운영체제에서 통과합니다.
    if sys.platform == "win32":
        return WindowsFullscreenProbe()
    else:
        return None


if sys.platform == "win32":
    import ctypes
    from ctypes import wintypes

    _shell32 = ctypes.WinDLL("shell32", use_last_error=True)
    _shell32.SHQueryUserNotificationState.argtypes = [ctypes.POINTER(ctypes.c_int)]
    _shell32.SHQueryUserNotificationState.restype = ctypes.c_long

    _user32 = ctypes.WinDLL("user32", use_last_error=True)
    _user32.GetForegroundWindow.argtypes = []
    _user32.GetForegroundWindow.restype = wintypes.HWND
    _user32.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    _user32.GetClassNameW.restype = ctypes.c_int
    _user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
    _user32.GetWindowRect.restype = wintypes.BOOL
    _user32.MonitorFromWindow.argtypes = [wintypes.HWND, wintypes.DWORD]
    _user32.MonitorFromWindow.restype = wintypes.HMONITOR
    _user32.SetThreadDpiAwarenessContext.argtypes = [ctypes.c_void_p]
    _user32.SetThreadDpiAwarenessContext.restype = ctypes.c_void_p

    class _MonitorInfo(ctypes.Structure):
        _fields_ = [
            ("cbSize", wintypes.DWORD),
            ("rcMonitor", wintypes.RECT),
            ("rcWork", wintypes.RECT),
            ("dwFlags", wintypes.DWORD),
        ]

    _user32.GetMonitorInfoW.argtypes = [wintypes.HMONITOR, ctypes.POINTER(_MonitorInfo)]
    _user32.GetMonitorInfoW.restype = wintypes.BOOL

    _MONITOR_DEFAULTTONULL = 0
    _CLASS_NAME_LENGTH = 256
    # 실제 화소로 읽게 하는 값(모니터마다 배율을 따로 앎, v2).
    _PER_MONITOR_AWARE_V2 = ctypes.c_void_p(-4)

    def _edges(rect: wintypes.RECT) -> Edges:
        return (rect.left, rect.top, rect.right, rect.bottom)

    def _is_foreground_fullscreen() -> bool:
        """맨 앞의 창이 프라이데이의 창이 아니고 모니터 전체를 덮었는지 봅니다. 읽지 못했으면 False."""
        previous = _user32.SetThreadDpiAwarenessContext(_PER_MONITOR_AWARE_V2)
        try:
            handle = _user32.GetForegroundWindow()
            if not handle:
                return False
            name = ctypes.create_unicode_buffer(_CLASS_NAME_LENGTH)
            _user32.GetClassNameW(handle, name, _CLASS_NAME_LENGTH)
            window = wintypes.RECT()
            if not _user32.GetWindowRect(handle, ctypes.byref(window)):
                return False
            monitor = _user32.MonitorFromWindow(handle, _MONITOR_DEFAULTTONULL)
            info = _MonitorInfo(cbSize=ctypes.sizeof(_MonitorInfo))
            if not monitor or not _user32.GetMonitorInfoW(monitor, ctypes.byref(info)):
                return False
            return is_fullscreen_window(name.value, _edges(window), _edges(info.rcMonitor))
        finally:
            if previous:
                _user32.SetThreadDpiAwarenessContext(previous)

    class WindowsFullscreenProbe:
        """Windows의 알림 상태로 `FullscreenProbe` 약속을 지킵니다."""

        def is_busy(self) -> bool:
            """화면 전체를 쓰는 프로그램이 앞에 있으면 True. 읽지 못했으면 없는 것으로 봅니다."""
            state = ctypes.c_int(0)
            result = _shell32.SHQueryUserNotificationState(ctypes.byref(state))
            if result != 0:
                return False
            # 전체 화면 프로그램이 앞에 있다고 할 때만 맨 앞의 창을 직접 봅니다.
            is_app = state.value == FULLSCREEN_APP_STATE
            return is_busy_state(
                state.value, is_foreground_fullscreen=is_app and _is_foreground_fullscreen()
            )
