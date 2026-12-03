"""
@file ports.py
@description 작업 실행기(SCH-PWR) — PC를 깨우고 깨어 있게 하는 일이 운영체제에 시키는 일의 약속입니다.
@module scheduler.power.ports
"""

from datetime import datetime
from enum import IntEnum
from typing import Protocol


class WakeTimerUnsupportedError(Exception):
    """이 운영체제나 PC가 깨우기 타이머를 지원하지 않을 때."""


class WakeTimer(Protocol):
    """절전이나 최대 절전에 든 PC를 정한 시각에 깨우는 타이머. 한 번에 시각 하나만 겁니다."""

    def set(self, at: datetime) -> None:
        """
        그 시각에 PC가 깨어나게 겁니다. 앞서 건 시각은 버립니다.

        @param at: 깨울 시각(시간대가 있는 값)
        @raises WakeTimerUnsupportedError: 깨우기 타이머를 지원하지 않을 때
        @raises OSError: 걸다가 오류가 났을 때
        """
        ...

    def cancel(self) -> None:
        """건 시각을 거둡니다. 건 것이 없어도 오류를 내지 않습니다."""
        ...


class AwakeLevel(IntEnum):
    """
    PC를 깨워 두는 정도.

    NONE은 Windows의 전원 설정대로 잠들게 두는 것, SYSTEM은 잠들지 않게만 하는 것,
    DISPLAY는 화면도 켜 두는 것입니다(울리는 알람과 알림의 카드를 볼 수 있게).
    """

    NONE = 0
    SYSTEM = 1
    DISPLAY = 2


class AwakeLock(Protocol):
    """할 일이 있는 동안 PC가 스스로 잠들지 않게 붙드는 것."""

    def hold(self, level: AwakeLevel) -> None:
        """
        붙드는 정도를 바꿉니다. NONE이면 놓습니다. 지원하지 않는 운영체제에서는 아무 일도 하지 않습니다.

        @param level: 새 정도
        @raises OSError: 운영체제가 받아들이지 않았을 때
        """
        ...
