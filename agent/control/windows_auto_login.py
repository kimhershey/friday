"""
@file windows_auto_login.py
@description PC 제어와 조회(HST-CTL) — Windows의 자동 로그인이 켜져 있는지 레지스트리에서 읽습니다.
@module agent.control.windows_auto_login

Windows에서만 씁니다. 값을 바꾸지 않습니다. 자동 로그인을 켜는 방법은 설치 문서에 있습니다.
"""

import sys
from typing import Protocol

_WINLOGON_KEY = r"SOFTWARE\Microsoft\Windows NT\CurrentVersion\Winlogon"
_VALUE_NAME = "AutoAdminLogon"
_ENABLED = "1"


def is_enabled_value(value: object) -> bool:
    """
    레지스트리의 값이 자동 로그인을 켠 것인지 봅니다. 글 "1"일 때만 켜진 것입니다.

    @param value: 읽은 값
    @returns: 켜져 있으면 True
    """
    return str(value).strip() == _ENABLED


class AutoLoginReader(Protocol):
    """Windows의 자동 로그인이 켜져 있는지 읽는 약속."""

    def read(self) -> bool | None:
        """켜져 있으면 True, 꺼져 있으면 False, 읽지 못하면 None."""
        ...


def build_auto_login_reader() -> AutoLoginReader | None:
    """
    이 운영체제에서 자동 로그인을 읽는 구현을 만듭니다.

    @returns: Windows면 구현, 그 밖이면 None
    """
    # 운영체제를 가르는 갈래는 둘 다 적어야 타입 검사가 양쪽 운영체제에서 통과합니다.
    if sys.platform == "win32":
        return WindowsAutoLoginReader()
    else:
        return None


if sys.platform == "win32":
    import winreg

    class WindowsAutoLoginReader:
        """레지스트리의 Winlogon 키에서 자동 로그인을 읽는 구현(`AutoLoginReader`)."""

        def read(self) -> bool | None:
            """켜져 있으면 True, 꺼져 있으면 False, 읽지 못하면 None."""
            try:
                with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, _WINLOGON_KEY) as key:
                    value, _kind = winreg.QueryValueEx(key, _VALUE_NAME)
            except FileNotFoundError:
                # 값이 없으면 자동 로그인을 켠 적이 없는 것입니다.
                return False
            except OSError:
                return None
            return is_enabled_value(value)
