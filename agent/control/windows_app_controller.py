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
import re
import subprocess
import sys
from collections.abc import Iterable
from pathlib import Path

from agent.control.app_names import fold_name
from agent.control.ports import AppController, AppWindow, InstalledApp, WindowShowState
from agent.control.windows_powershell import run_powershell
from shared.protocol.host_control import ScreenRect

# 설치 목록을 모으는 PowerShell 구문. 출력은 JSON입니다.
_LIST_APPS_SCRIPT = "Get-StartApps | Select-Object Name, AppID | ConvertTo-Json -Compress"
_LIST_APPS_SECONDS = 30.0
_APPS_FOLDER = "shell:AppsFolder\\{launch_id}"
# 시작 메뉴에 없는 게임. 게임 런처가 설치 기록(프로그램 제거 목록)에 남긴 키 이름과, 그 게임을 여는
# 런처의 주소입니다. Steam 게임과 STOVE 게임(로스트아크 따위)은 시작 메뉴에 항목을 두지 않곤 합니다.
_LAUNCHER_GAMES: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"^Steam App (\d+)$"), "steam://rungameid/{number}"),
    (re.compile(r"^Stove App (\d+)$"), "sgup://run/{number}"),
)
_UNINSTALL_KEY = "Software\\Microsoft\\Windows\\CurrentVersion\\Uninstall"
# 실행 식별 값이 주소("steam://…")인지.
_URL_LAUNCH = re.compile(r"^[a-z][a-z0-9+.-]*://", re.IGNORECASE)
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


def launcher_games(entries: Iterable[tuple[str, str]], known: Iterable[str]) -> list[InstalledApp]:
    """
    게임 런처가 설치 기록에 남긴 항목을, 그 런처의 주소로 여는 설치된 프로그램으로 바꿉니다.

    @param entries: 설치 기록의 (키 이름, 보이는 이름). "Steam App 578080", "PUBG: BATTLEGROUNDS" 따위
    @param known: 시작 메뉴에서 이미 모은 이름. 같은 이름의 게임은 시작 메뉴의 항목을 쓰므로 더하지 않습니다
    @returns: 런처가 여는 게임들(같은 게임은 한 번만)
    """
    seen = {fold_name(name) for name in known}
    games: list[InstalledApp] = []
    for key, display_name in entries:
        name = display_name.strip()
        folded = fold_name(name)
        if not folded or folded in seen:
            continue
        for pattern, address in _LAUNCHER_GAMES:
            matched = pattern.match(key.strip())
            if matched is not None:
                seen.add(folded)
                games.append(InstalledApp(name=name, launch_id=address.format(number=matched[1])))
                break
    return games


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
    import winreg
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
    _INPUT_MOUSE = 0
    _MOUSEEVENTF_MOVE = 0x0001

    class _MouseInput(ctypes.Structure):
        _fields_ = (
            ("dx", wintypes.LONG),
            ("dy", wintypes.LONG),
            ("mouseData", wintypes.DWORD),
            ("dwFlags", wintypes.DWORD),
            ("time", wintypes.DWORD),
            ("dwExtraInfo", ctypes.c_size_t),
        )

    class _Input(ctypes.Structure):
        # INPUT 가운데 마우스 입력만 씁니다. 크기는 운영체제의 INPUT과 같습니다.
        _fields_ = (("type", wintypes.DWORD), ("mi", _MouseInput))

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
    _user32.SendInput.argtypes = [wintypes.UINT, ctypes.POINTER(_Input), ctypes.c_int]
    _user32.SendInput.restype = wintypes.UINT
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

    def _is_own_process(pid: int) -> bool:
        """이 프로세스이거나 이 프로세스가 띄운 프로세스(자식, 손자)인지 봅니다. 읽지 못했으면 False."""
        own = os.getpid()
        if pid == own:
            return True
        try:
            return any(parent.pid == own for parent in psutil.Process(pid).parents())
        except psutil.Error:
            return False

    def _process_name(pid: int) -> str | None:
        try:
            return psutil.Process(pid).name()
        except psutil.Error:
            return None

    def _uninstall_entries() -> list[tuple[str, str]]:
        """프로그램 제거 목록에서 게임 런처가 남긴 항목의 (키 이름, 보이는 이름)을 모읍니다."""
        places = (
            (winreg.HKEY_LOCAL_MACHINE, winreg.KEY_WOW64_64KEY),
            (winreg.HKEY_LOCAL_MACHINE, winreg.KEY_WOW64_32KEY),
            (winreg.HKEY_CURRENT_USER, 0),
        )
        entries: list[tuple[str, str]] = []
        for root, view in places:
            try:
                with winreg.OpenKey(root, _UNINSTALL_KEY, 0, winreg.KEY_READ | view) as parent:
                    for index in range(winreg.QueryInfoKey(parent)[0]):
                        key = winreg.EnumKey(parent, index)
                        if not any(pattern.match(key) for pattern, _ in _LAUNCHER_GAMES):
                            continue
                        try:
                            with winreg.OpenKey(parent, key) as child:
                                display_name, _kind = winreg.QueryValueEx(child, "DisplayName")
                        except OSError:
                            continue
                        if isinstance(display_name, str):
                            entries.append((key, display_name))
            except OSError:
                continue
        return entries

    class WindowsAppController:
        """Windows의 시작 메뉴 목록과 user32로 프로그램과 창을 다루는 구현."""

        def __init__(self) -> None:
            # 배율이 다른 모니터에서도 자리가 실제 화소로 나오게 합니다. 이미 정해져 있으면 그대로 둡니다.
            _user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(_DPI_AWARENESS_PER_MONITOR_V2))

        def installed(self) -> list[InstalledApp]:
            """시작 메뉴의 앱 목록과, 시작 메뉴에 없이 게임 런처가 설치한 게임을 모읍니다."""
            output = run_powershell(_LIST_APPS_SCRIPT, seconds=_LIST_APPS_SECONDS)
            apps = parse_start_apps(output)
            return [*apps, *launcher_games(_uninstall_entries(), (app.name for app in apps))]

        def launch(self, app: InstalledApp) -> None:
            """시작 메뉴에서 누른 것처럼 프로그램을 실행합니다. 런처의 주소면 그 런처에 맡깁니다."""
            if _URL_LAUNCH.match(app.launch_id):
                # 런처가 관리자 권한을 물으면(STOVE) 사용자가 답할 때까지 실행 요청이 돌아오지 않습니다.
                # 기다리지 않도록 탐색기에 주소를 넘기고 바로 돌아옵니다.
                explorer = Path(os.environ.get("SYSTEMROOT", "C:\\Windows")) / "explorer.exe"
                subprocess.Popen([str(explorer), app.launch_id], close_fds=True)  # noqa: S603
                return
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

        def is_own_foreground(self) -> bool:
            """맨 앞의 창이 이 프로세스나 그 자식 프로세스(프라이데이의 판을 띄우는 쪽)의 것인지 봅니다."""
            handle = _user32.GetForegroundWindow()
            if not handle:
                return False
            pid = wintypes.DWORD(0)
            _user32.GetWindowThreadProcessId(handle, ctypes.byref(pid))
            return _is_own_process(pid.value)

        def focus(self, window: AppWindow) -> bool:
            """창을 맨 앞으로 가져옵니다. 최소화돼 있으면 되돌립니다."""
            if _user32.IsIconic(window.handle):
                _user32.ShowWindow(window.handle, _SW_RESTORE)
            # 뒤에서 도는 프로세스는 창을 앞으로 가져올 수 없어, 제자리 마우스 이동을 넣어 마지막 입력을 이
            # 프로세스가 넣은 것으로 만듭니다. 전에는 Alt를 눌렀다 뗐는데, 앞으로 온 창이 그 Alt를 받아 단축키
            # 표시(계산기의 H, I, M)를 띄우고 다음에 누르는 키를 가로챘습니다.
            nudge = _Input(type=_INPUT_MOUSE, mi=_MouseInput(0, 0, 0, _MOUSEEVENTF_MOVE, 0, 0))
            _user32.SendInput(1, ctypes.byref(nudge), ctypes.sizeof(_Input))
            return bool(_user32.SetForegroundWindow(window.handle))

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
