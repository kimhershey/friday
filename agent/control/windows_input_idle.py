"""
@file windows_input_idle.py
@description PC 제어와 조회(HST-CTL-05) — Windows에서 사용자가 키보드와 마우스를 마지막으로 쓴 뒤로 흐른 시간을 잽니다(PW-04).
@module agent.control.windows_input_idle

Windows에서만 씁니다. 다른 운영체제에서는 이 모듈에 구현이 없습니다(`build_idle_probe`가 None을 내줌).
호스트 에이전트가 사용자의 로그인 세션에서 돌기 때문에 그 사용자의 입력을 볼 수 있습니다.
"""

import sys

from agent.control.ports import IdleProbe

# Windows가 켜진 뒤로 센 밀리초(32비트)는 49.7일마다 0으로 돌아갑니다.
_TICK_WRAP = 1 << 32


def idle_milliseconds(now_tick: int, last_input_tick: int) -> int:
    """
    마지막 입력 뒤로 흐른 밀리초를 셉니다. 센 값이 0으로 돌아간 경우에도 맞게 셉니다.

    @param now_tick: 지금의 값(Windows가 켜진 뒤로 센 밀리초, 32비트)
    @param last_input_tick: 마지막 입력 때의 값
    @returns: 흐른 밀리초
    """
    return (now_tick - last_input_tick) % _TICK_WRAP


def build_idle_probe() -> IdleProbe | None:
    """
    이 운영체제에서 사용자의 입력이 없던 시간을 재는 구현을 만듭니다.

    @returns: Windows면 구현, 그 밖이면 None(그 명령을 받지 않음)
    """
    # 운영체제를 가르는 갈래는 둘 다 적어야 타입 검사가 양쪽 운영체제에서 통과합니다.
    if sys.platform == "win32":
        return WindowsIdleProbe()
    else:
        return None


if sys.platform == "win32":
    import ctypes
    from ctypes import wintypes

    class _LastInputInfo(ctypes.Structure):
        _fields_ = (("cbSize", wintypes.UINT), ("dwTime", wintypes.DWORD))

    _user32 = ctypes.WinDLL("user32", use_last_error=True)
    _kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _user32.GetLastInputInfo.argtypes = [ctypes.POINTER(_LastInputInfo)]
    _user32.GetLastInputInfo.restype = wintypes.BOOL
    _kernel32.GetTickCount.argtypes = []
    _kernel32.GetTickCount.restype = wintypes.DWORD

    class WindowsIdleProbe:
        """Windows에 마지막 입력의 때를 물어 재는 구현."""

        def idle_seconds(self) -> float:
            """마지막 입력 뒤로 흐른 시간(초). 절전이나 최대 절전에 든 시간도 들어갑니다."""
            info = _LastInputInfo()
            info.cbSize = ctypes.sizeof(_LastInputInfo)
            if not _user32.GetLastInputInfo(ctypes.byref(info)):
                raise ctypes.WinError(ctypes.get_last_error())
            now_tick = int(_kernel32.GetTickCount())
            return idle_milliseconds(now_tick, int(info.dwTime)) / 1000
