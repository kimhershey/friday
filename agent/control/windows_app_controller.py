"""
@file windows_app_controller.py
@description PC 제어와 조회(HST-CTL-02) — Windows에서 설치된 프로그램을 모으고, 실행하고, 창을 찾아 앞으로 가져오고 닫습니다(PC-01).
@module agent.control.windows_app_controller

Windows에서만 씁니다. 다른 운영체제에서는 이 모듈에 구현이 없습니다(`build_app_controller`가 None을 내줌).
- 설치 목록: 시작 메뉴의 앱 목록(`Get-StartApps`). 데스크톱 프로그램과 스토어 앱이 함께 나옵니다.
- 실행: 시작 메뉴와 같은 길(`shell:AppsFolder`)로 엽니다.
- 창: user32의 창 목록에서 보이는 최상위 창만 고릅니다.
- 창의 자리: 눈에 보이는 테두리를 기준으로 합니다. Windows의 창은 보이지 않는 테두리가 있어 그만큼을 더해 옮깁니다.
"""

import json
import os
import subprocess
import sys

from agent.control.ports import AppController, AppWindow, InstalledApp, WindowShowState
from shared.protocol.host_control import ScreenRect

# 설치 목록을 모으는 PowerShell 구문. 출력은 UTF-8의 JSON입니다.
_LIST_APPS_SCRIPT = (
    "[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false); "
    "Get-StartApps | Select-Object Name, AppID | ConvertTo-Json -Compress"
)
_LIST_APPS_SECONDS = 30.0
_APPS_FOLDER = "shell:AppsFolder\\{launch_id}"
# 스토어 앱의 창을 대신 띄우는 프로세스. 이 창들은 제목으로 묶고, 프로세스를 강제로 끝내지 않습니다.
_FRAME_HOST = "applicationframehost.exe"


def parse_start_apps(output: str) -> list[InstalledApp]:
    """
    `Get-StartApps`의 JSON 출력을 설치된 프로그램의 목록으로 바꿉니다.

    @param output: PowerShell이 낸 JSON(항목이 하나면 객체, 여럿이면 배열)
    @returns: 이름과 실행 식별 값이 모두 있는 항목들
    """
    text = output.strip().lstrip("﻿")
    if not text:
        return []
    try:
        loaded = json.loads(text)
    except json.JSONDecodeError:
        return []
    entries = loaded if isinstance(loaded, list) else [loaded]
    apps: list[InstalledApp] = []
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        name, launch_id = entry.get("Name"), entry.get("AppID")
        if isinstance(name, str) and isinstance(launch_id, str) and name.strip() and launch_id:
            apps.append(InstalledApp(name=name.strip(), launch_id=launch_id))
    return apps


def build_app_controller() -> AppController | None:
    """
    이 운영체제에서 프로그램과 창을 다루는 구현을 만듭니다.

    @returns: Windows면 구현, 그 밖이면 None(프로그램 명령을 받지 않음)
    """
    # 운영체제를 가르는 갈래는 둘 다 적어야 타입 검사가 양쪽 운영체제에서 통과합니다.
    if sys.platform == "win32":
        return WindowsAppController()
    else:
        return None


if sys.platform == "win32":
    import ctypes
    import shutil
    from ctypes import wintypes

    import psutil

    _GW_OWNER = 4
    _GWL_EXSTYLE = -20
    _WS_EX_TOOLWINDOW = 0x00000080
    _DWMWA_CLOAKED = 14
    _DWMWA_EXTENDED_FRAME_BOUNDS = 9
    _SW_MAXIMIZE = 3
    _SW_MINIMIZE = 6
    _SW_RESTORE = 9
    _SWP_NOZORDER = 0x0004
    _SWP_NOACTIVATE = 0x0010
    _MONITORINFOF_PRIMARY = 0x00000001
    # 모니터마다의 배율을 스스로 다루겠다는 값. 이래야 창의 자리가 실제 화소로 나옵니다.
    _DPI_AWARENESS_PER_MONITOR_V2 = -4
    _SHOW_COMMANDS = {
        WindowShowState.MINIMIZED: _SW_MINIMIZE,
        WindowShowState.MAXIMIZED: _SW_MAXIMIZE,
        WindowShowState.NORMAL: _SW_RESTORE,
    }

    class _MonitorInfo(ctypes.Structure):
        _fields_ = (
            ("cbSize", wintypes.DWORD),
            ("rcMonitor", wintypes.RECT),
            ("rcWork", wintypes.RECT),
            ("dwFlags", wintypes.DWORD),
        )

    _WM_CLOSE = 0x0010
    _VK_MENU = 0x12
    _KEYEVENTF_KEYUP = 0x0002

    _user32 = ctypes.WinDLL("user32", use_last_error=True)
    _dwmapi = ctypes.WinDLL("dwmapi", use_last_error=True)
    _EnumWindowsProc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    _EnumMonitorsProc = ctypes.WINFUNCTYPE(
        wintypes.BOOL,
        wintypes.HMONITOR,
        wintypes.HDC,
        ctypes.POINTER(wintypes.RECT),
        wintypes.LPARAM,
    )

    # 64비트에서 창의 식별 값이 잘리지 않게 인자와 결과의 형을 적어 둡니다.
    _user32.EnumWindows.argtypes = [_EnumWindowsProc, wintypes.LPARAM]
    _user32.EnumWindows.restype = wintypes.BOOL
    _user32.GetForegroundWindow.argtypes = []
    _user32.GetForegroundWindow.restype = wintypes.HWND
    _user32.IsWindowVisible.argtypes = [wintypes.HWND]
    _user32.IsWindowVisible.restype = wintypes.BOOL
    _user32.IsIconic.argtypes = [wintypes.HWND]
    _user32.IsIconic.restype = wintypes.BOOL
    _user32.GetWindow.argtypes = [wintypes.HWND, wintypes.UINT]
    _user32.GetWindow.restype = wintypes.HWND
    _user32.GetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int]
    _user32.GetWindowLongW.restype = wintypes.LONG
    _user32.GetWindowTextLengthW.argtypes = [wintypes.HWND]
    _user32.GetWindowTextLengthW.restype = ctypes.c_int
    _user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    _user32.GetWindowTextW.restype = ctypes.c_int
    _user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    _user32.GetWindowThreadProcessId.restype = wintypes.DWORD
    _user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
    _user32.ShowWindow.restype = wintypes.BOOL
    _user32.SetForegroundWindow.argtypes = [wintypes.HWND]
    _user32.SetForegroundWindow.restype = wintypes.BOOL
    _user32.PostMessageW.argtypes = [
        wintypes.HWND,
        wintypes.UINT,
        wintypes.WPARAM,
        wintypes.LPARAM,
    ]
    _user32.PostMessageW.restype = wintypes.BOOL
    _user32.keybd_event.argtypes = [
        wintypes.BYTE,
        wintypes.BYTE,
        wintypes.DWORD,
        ctypes.c_void_p,
    ]
    _user32.keybd_event.restype = None
    _dwmapi.DwmGetWindowAttribute.argtypes = [
        wintypes.HWND,
        wintypes.DWORD,
        ctypes.c_void_p,
        wintypes.DWORD,
    ]
    _dwmapi.DwmGetWindowAttribute.restype = ctypes.c_long
    _user32.IsZoomed.argtypes = [wintypes.HWND]
    _user32.IsZoomed.restype = wintypes.BOOL
    _user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
    _user32.GetWindowRect.restype = wintypes.BOOL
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

    def _to_screen_rect(rect: wintypes.RECT) -> ScreenRect:
        return ScreenRect(
            left=rect.left,
            top=rect.top,
            width=max(rect.right - rect.left, 0),
            height=max(rect.bottom - rect.top, 0),
        )

    def _outer_rect(handle: int) -> wintypes.RECT:
        """보이지 않는 테두리까지 넣은 창의 자리를 읽습니다."""
        rect = wintypes.RECT()
        if not _user32.GetWindowRect(handle, ctypes.byref(rect)):
            raise ctypes.WinError(ctypes.get_last_error())
        return rect

    def _visible_rect(handle: int) -> wintypes.RECT:
        """눈에 보이는 테두리의 자리를 읽습니다. 알 수 없으면 창의 자리 그대로입니다."""
        rect = wintypes.RECT()
        result = _dwmapi.DwmGetWindowAttribute(
            handle, _DWMWA_EXTENDED_FRAME_BOUNDS, ctypes.byref(rect), ctypes.sizeof(rect)
        )
        return rect if result == 0 else _outer_rect(handle)

    def _title(handle: int) -> str:
        """창의 제목을 읽습니다."""
        length = _user32.GetWindowTextLengthW(handle)
        if length <= 0:
            return ""
        buffer = ctypes.create_unicode_buffer(length + 1)
        _user32.GetWindowTextW(handle, buffer, length + 1)
        return buffer.value

    def _is_cloaked(handle: int) -> bool:
        """보이는 것으로 나오지만 실제로는 가려 둔 창인지 봅니다(멈춰 둔 스토어 앱, 다른 가상 데스크톱)."""
        cloaked = wintypes.DWORD(0)
        result = _dwmapi.DwmGetWindowAttribute(
            handle, _DWMWA_CLOAKED, ctypes.byref(cloaked), ctypes.sizeof(cloaked)
        )
        return result == 0 and cloaked.value != 0

    def _is_app_window(handle: int) -> bool:
        """작업 표시줄에 보이는 종류의 창인지 봅니다."""
        if not _user32.IsWindowVisible(handle):
            return False
        # 다른 창에 딸린 창(대화 상자)과 도구 창은 뺍니다.
        if _user32.GetWindow(handle, _GW_OWNER):
            return False
        if _user32.GetWindowLongW(handle, _GWL_EXSTYLE) & _WS_EX_TOOLWINDOW:
            return False
        return not _is_cloaked(handle)

    def _process_name(pid: int) -> str | None:
        try:
            return psutil.Process(pid).name()
        except psutil.Error:
            return None

    class WindowsAppController:
        """Windows의 시작 메뉴 목록과 user32로 프로그램과 창을 다루는 구현."""

        def __init__(self) -> None:
            # 배율이 다른 모니터에서도 자리가 실제 화소로 나오게 합니다. 이미 정해져 있으면 그대로 둡니다.
            _user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(_DPI_AWARENESS_PER_MONITOR_V2))

        def installed(self) -> list[InstalledApp]:
            """시작 메뉴의 앱 목록을 모읍니다."""
            executable = shutil.which("powershell.exe") or shutil.which("pwsh.exe")
            if executable is None:
                raise OSError("PowerShell을 찾지 못했습니다.")
            completed = subprocess.run(  # noqa: S603 - 실행 파일과 구문이 모두 고정입니다.
                [
                    executable,
                    "-NoLogo",
                    "-NoProfile",
                    "-NonInteractive",
                    "-Command",
                    _LIST_APPS_SCRIPT,
                ],
                capture_output=True,
                timeout=_LIST_APPS_SECONDS,
                check=False,
                creationflags=subprocess.CREATE_NO_WINDOW,
            )
            return parse_start_apps(completed.stdout.decode("utf-8", errors="replace"))

        def launch(self, app: InstalledApp) -> None:
            """시작 메뉴에서 누른 것처럼 프로그램을 실행합니다."""
            os.startfile(_APPS_FOLDER.format(launch_id=app.launch_id))  # noqa: S606

        def windows(self) -> list[AppWindow]:
            """보이는 최상위 창을 앞에 있는 것부터 모읍니다."""
            foreground = _user32.GetForegroundWindow()
            found: list[AppWindow] = []

            def visit(handle: int, _extra: int) -> bool:
                if not _is_app_window(handle):
                    return True
                title = _title(handle)
                pid = wintypes.DWORD(0)
                _user32.GetWindowThreadProcessId(handle, ctypes.byref(pid))
                name = _process_name(pid.value)
                if not title or name is None:
                    return True
                # 스토어 앱의 창은 같은 프로세스가 대신 띄우므로, 창의 제목으로 프로그램을 가립니다.
                is_hosted = name.casefold() == _FRAME_HOST
                found.append(
                    AppWindow(
                        handle=int(handle),
                        pid=pid.value,
                        app_name=title if is_hosted else name,
                        title=title,
                        is_foreground=handle == foreground,
                        can_kill=not is_hosted,
                    )
                )
                return True

            _user32.EnumWindows(_EnumWindowsProc(visit), 0)
            return found

        def focus(self, window: AppWindow) -> bool:
            """창을 맨 앞으로 가져옵니다. 최소화돼 있으면 되돌립니다."""
            if _user32.IsIconic(window.handle):
                _user32.ShowWindow(window.handle, _SW_RESTORE)
            # 뒤에서 도는 프로세스는 창을 앞으로 가져올 수 없어, Alt 키를 잠깐 눌러 허락을 얻습니다.
            _user32.keybd_event(_VK_MENU, 0, 0, None)
            try:
                return bool(_user32.SetForegroundWindow(window.handle))
            finally:
                _user32.keybd_event(_VK_MENU, 0, _KEYEVENTF_KEYUP, None)

        def request_close(self, window: AppWindow) -> None:
            """창에 닫으라고 알립니다(닫기 단추를 누른 것과 같음)."""
            _user32.PostMessageW(window.handle, _WM_CLOSE, 0, 0)

        def kill(self, pid: int) -> None:
            """프로세스를 강제로 끝냅니다. 이미 끝났으면 아무 일도 하지 않습니다."""
            try:
                psutil.Process(pid).kill()
            except psutil.NoSuchProcess:
                return
            except psutil.AccessDenied as error:
                raise PermissionError("이 프로세스를 끝낼 권한이 없습니다.") from error

        def show_state(self, window: AppWindow) -> WindowShowState:
            """창이 보통인지, 최소화나 최대화돼 있는지 봅니다."""
            if _user32.IsIconic(window.handle):
                return WindowShowState.MINIMIZED
            if _user32.IsZoomed(window.handle):
                return WindowShowState.MAXIMIZED
            return WindowShowState.NORMAL

        def set_show_state(self, window: AppWindow, state: WindowShowState) -> None:
            """창을 최소화하거나, 최대화하거나, 보통 크기로 되돌립니다."""
            _user32.ShowWindow(window.handle, _SHOW_COMMANDS[state])

        def frame(self, window: AppWindow) -> ScreenRect:
            """창의 눈에 보이는 테두리의 자리와 크기를 내줍니다."""
            return _to_screen_rect(_visible_rect(window.handle))

        def move(self, window: AppWindow, rect: ScreenRect) -> None:
            """창의 눈에 보이는 테두리가 주어진 자리와 크기가 되게 옮깁니다."""
            # 보이지 않는 테두리의 두께만큼 넓혀서 옮겨야 화면의 가장자리에 틈이 생기지 않습니다.
            outer, visible = _outer_rect(window.handle), _visible_rect(window.handle)
            left_margin = visible.left - outer.left
            top_margin = visible.top - outer.top
            right_margin = outer.right - visible.right
            bottom_margin = outer.bottom - visible.bottom
            is_moved = _user32.SetWindowPos(
                window.handle,
                None,
                rect.left - left_margin,
                rect.top - top_margin,
                rect.width + left_margin + right_margin,
                rect.height + top_margin + bottom_margin,
                _SWP_NOZORDER | _SWP_NOACTIVATE,
            )
            if not is_moved:
                raise ctypes.WinError(ctypes.get_last_error())

        def work_areas(self) -> list[ScreenRect]:
            """모니터마다 작업 표시줄을 뺀 자리를 내줍니다. 주 모니터가 먼저입니다."""
            primary: list[ScreenRect] = []
            others: list[ScreenRect] = []

            def visit(monitor: int, _device: int, _rect: object, _extra: int) -> bool:
                info = _MonitorInfo()
                info.cbSize = ctypes.sizeof(_MonitorInfo)
                if not _user32.GetMonitorInfoW(monitor, ctypes.byref(info)):
                    return True
                area = _to_screen_rect(info.rcWork)
                is_primary = bool(info.dwFlags & _MONITORINFOF_PRIMARY)
                (primary if is_primary else others).append(area)
                return True

            _user32.EnumDisplayMonitors(None, None, _EnumMonitorsProc(visit), 0)
            return primary + others
