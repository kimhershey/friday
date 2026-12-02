"""
@file windows_media_keys.py
@description PC 제어와 조회(HST-CTL-02) — Windows에서 키보드의 미디어 키를 눌러 재생 중인 미디어를 다룹니다(PC-08).
@module agent.control.windows_media_keys

Windows에서만 씁니다. 다른 운영체제에서는 이 모듈에 구현이 없습니다(`build_media_controller`가 None을 내줌).
"""

import sys

from agent.control.ports import MediaController
from shared.protocol.host_control import MediaAction


def build_media_controller() -> MediaController | None:
    """
    이 운영체제에서 미디어 키를 누르는 구현을 만듭니다.

    @returns: Windows면 구현, 그 밖이면 None(미디어 명령을 받지 않음)
    """
    # 운영체제를 가르는 갈래는 둘 다 적어야 타입 검사가 양쪽 운영체제에서 통과합니다.
    if sys.platform == "win32":
        return WindowsMediaKeys()
    else:
        return None


if sys.platform == "win32":
    import ctypes
    from ctypes import wintypes

    _KEYEVENTF_KEYUP = 0x0002
    # 미디어 키의 가상 키 값.
    _VIRTUAL_KEYS = {
        MediaAction.NEXT: 0xB0,
        MediaAction.PREVIOUS: 0xB1,
        MediaAction.STOP: 0xB2,
        MediaAction.PLAY_PAUSE: 0xB3,
    }

    _user32 = ctypes.WinDLL("user32", use_last_error=True)
    _user32.keybd_event.argtypes = [
        wintypes.BYTE,
        wintypes.BYTE,
        wintypes.DWORD,
        ctypes.c_void_p,
    ]
    _user32.keybd_event.restype = None

    class WindowsMediaKeys:
        """키보드의 미디어 키를 누른 것처럼 Windows에 알리는 구현."""

        def press(self, action: MediaAction) -> None:
            """미디어 키를 한 번 눌렀다 뗍니다."""
            key = _VIRTUAL_KEYS[action]
            _user32.keybd_event(key, 0, 0, None)
            _user32.keybd_event(key, 0, _KEYEVENTF_KEYUP, None)
