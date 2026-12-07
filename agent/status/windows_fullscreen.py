"""
@file windows_fullscreen.py
@description 전체 화면 프로그램 감지(HST-STAT-06) — Windows에 화면을 독점하는 프로그램이 앞에 있는지 묻습니다.
@module agent.status.windows_fullscreen

Windows에서만 씁니다. 다른 운영체제에서는 이 모듈에 구현이 없습니다(`build_fullscreen_probe`가 None을 내줌).

Windows가 알림을 띄워도 되는지 정할 때 쓰는 상태를 그대로 읽습니다. 게임이나 영상처럼 화면 전체를 쓰는
프로그램이 앞에 있거나 발표 중이면 "바쁨"으로 봅니다. 이때는 막과 마크를 띄우지 않습니다(UI-10).
"""

import sys

from agent.status.ports import FullscreenProbe

# Windows가 알려 주는 상태 가운데 화면을 독점하는 것으로 보는 값:
# 전체 화면 프로그램이 앞에 있음(2), Direct3D 전체 화면(3), 발표 모드(4).
BUSY_STATES: frozenset[int] = frozenset({2, 3, 4})


def is_busy_state(state: int) -> bool:
    """
    Windows가 알려 준 상태가 화면을 독점하는 프로그램이 있다는 뜻인지 봅니다.

    @param state: `SHQueryUserNotificationState`가 알려 준 값
    @returns: 화면을 독점하는 프로그램이 앞에 있으면 True
    """
    return state in BUSY_STATES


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

    _shell32 = ctypes.WinDLL("shell32", use_last_error=True)
    _shell32.SHQueryUserNotificationState.argtypes = [ctypes.POINTER(ctypes.c_int)]
    _shell32.SHQueryUserNotificationState.restype = ctypes.c_long

    class WindowsFullscreenProbe:
        """Windows의 알림 상태로 `FullscreenProbe` 약속을 지킵니다."""

        def is_busy(self) -> bool:
            """화면 전체를 쓰는 프로그램이 앞에 있으면 True. 읽지 못했으면 없는 것으로 봅니다."""
            state = ctypes.c_int(0)
            result = _shell32.SHQueryUserNotificationState(ctypes.byref(state))
            if result != 0:
                return False
            return is_busy_state(state.value)
