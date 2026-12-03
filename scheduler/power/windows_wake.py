"""
@file windows_wake.py
@description 작업 실행기(SCH-PWR) — Windows의 깨우기 타이머와 잠들지 않게 붙들기(SC-05, PW-02).
@module scheduler.power.windows_wake

Windows에서만 씁니다. 다른 운영체제에서는 지원하지 않는다고 알리는 구현을 내줍니다.
- 깨우기 타이머는 기다릴 수 있는 타이머(waitable timer)를 "깨우기"로 겁니다. 이 프로세스가 살아 있는
  동안만 걸려 있으므로, PC가 절전이나 최대 절전에 들 때 작업 실행기가 떠 있어야 합니다.
- Windows의 전원 설정에서 "절전 모드 해제 타이머 허용"이 켜져 있어야 실제로 깨어납니다.
- 붙들기는 걸었던 스레드에서만 풀 수 있어, 같은 스레드(이벤트 루프)에서만 부릅니다.
"""

import sys
from datetime import UTC, datetime

from scheduler.power.ports import AwakeLevel, AwakeLock, WakeTimer, WakeTimerUnsupportedError

# Windows의 시각(FILETIME)은 1601년 1월 1일(UTC)부터 센 100나노초의 수입니다.
_FILETIME_EPOCH = datetime(1601, 1, 1, tzinfo=UTC)
_TICKS_PER_SECOND = 10_000_000
_UNSUPPORTED_OS = "이 운영체제에서는 깨우기 타이머를 쓸 수 없습니다."
_UNSUPPORTED_PC = "이 PC는 깨우기 타이머를 지원하지 않습니다."

# SetThreadExecutionState의 값.
_ES_CONTINUOUS = 0x80000000
_ES_SYSTEM_REQUIRED = 0x00000001
_ES_DISPLAY_REQUIRED = 0x00000002


def to_filetime(moment: datetime) -> int:
    """
    시각을 Windows의 시각(FILETIME)으로 바꿉니다.

    @param moment: 시간대가 있는 시각
    @returns: 1601년 1월 1일(UTC)부터 센 100나노초의 수
    @raises ValueError: 시간대가 없는 시각일 때
    """
    if moment.tzinfo is None:
        raise ValueError("시간대가 없는 시각은 깨우기 타이머에 걸 수 없습니다.")
    elapsed = moment - _FILETIME_EPOCH
    whole_seconds = elapsed.days * 86_400 + elapsed.seconds
    return whole_seconds * _TICKS_PER_SECOND + elapsed.microseconds * 10


def execution_state(level: AwakeLevel) -> int:
    """
    붙드는 정도를 SetThreadExecutionState의 값으로 바꿉니다.

    @param level: 붙드는 정도
    @returns: 계속 유지한다는 표시와, 그 정도에 맞는 표시
    """
    state = _ES_CONTINUOUS
    if level >= AwakeLevel.SYSTEM:
        state |= _ES_SYSTEM_REQUIRED
    if level >= AwakeLevel.DISPLAY:
        state |= _ES_DISPLAY_REQUIRED
    return state


class UnsupportedWakeTimer:
    """깨우기 타이머가 없는 운영체제에서 쓰는 구현. 걸 때마다 지원하지 않는다고 알립니다."""

    def set(self, at: datetime) -> None:
        """걸지 못한다고 알립니다."""
        raise WakeTimerUnsupportedError(_UNSUPPORTED_OS)

    def cancel(self) -> None:
        """건 것이 없으므로 아무 일도 하지 않습니다."""


class NoAwakeLock:
    """붙들기가 없는 운영체제에서 쓰는 구현. 아무 일도 하지 않습니다."""

    def hold(self, level: AwakeLevel) -> None:
        """아무 일도 하지 않습니다."""


def build_wake_timer() -> WakeTimer:
    """
    이 운영체제의 깨우기 타이머를 만듭니다.

    @returns: Windows면 실제 타이머, 그 밖이면 지원하지 않는다고 알리는 구현
    """
    # 운영체제를 가르는 갈래는 둘 다 적어야 타입 검사가 양쪽 운영체제에서 통과합니다.
    if sys.platform == "win32":
        return WindowsWakeTimer()
    else:
        return UnsupportedWakeTimer()


def build_awake_lock() -> AwakeLock:
    """
    이 운영체제의 붙들기를 만듭니다.

    @returns: Windows면 실제 구현, 그 밖이면 아무 일도 하지 않는 구현
    """
    if sys.platform == "win32":
        return WindowsAwakeLock()
    else:
        return NoAwakeLock()


if sys.platform == "win32":
    import ctypes
    from ctypes import wintypes

    _ERROR_NOT_SUPPORTED = 50

    _kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _kernel32.CreateWaitableTimerW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR]
    _kernel32.CreateWaitableTimerW.restype = wintypes.HANDLE
    _kernel32.SetWaitableTimer.argtypes = [
        wintypes.HANDLE,
        ctypes.POINTER(wintypes.LARGE_INTEGER),
        wintypes.LONG,
        ctypes.c_void_p,
        ctypes.c_void_p,
        wintypes.BOOL,
    ]
    _kernel32.SetWaitableTimer.restype = wintypes.BOOL
    _kernel32.CancelWaitableTimer.argtypes = [wintypes.HANDLE]
    _kernel32.CancelWaitableTimer.restype = wintypes.BOOL
    _kernel32.SetThreadExecutionState.argtypes = [wintypes.DWORD]
    _kernel32.SetThreadExecutionState.restype = wintypes.DWORD

    def _last_error() -> OSError:
        return ctypes.WinError(ctypes.get_last_error())

    class WindowsWakeTimer:
        """Windows의 기다릴 수 있는 타이머로 PC를 깨우는 구현."""

        def __init__(self) -> None:
            self._handle: int | None = None

        def _open(self) -> int:
            """타이머를 처음 쓸 때 한 번 만듭니다. 프로세스가 끝날 때까지 들고 있습니다."""
            if self._handle is not None:
                return self._handle
            handle = _kernel32.CreateWaitableTimerW(None, True, None)
            if not handle:
                raise _last_error()
            self._handle = int(handle)
            return self._handle

        def set(self, at: datetime) -> None:
            """그 시각에 PC가 깨어나게 겁니다."""
            handle = self._open()
            due = wintypes.LARGE_INTEGER(to_filetime(at))
            ctypes.set_last_error(0)
            # 마지막 인자가 "절전에서 깨우기"입니다. 되풀이하지 않고 한 번만 겁니다.
            if not _kernel32.SetWaitableTimer(handle, ctypes.byref(due), 0, None, None, True):
                raise _last_error()
            # 걸리기는 했지만 PC가 깨우기를 지원하지 않으면 이 오류 값이 남습니다.
            if ctypes.get_last_error() == _ERROR_NOT_SUPPORTED:
                raise WakeTimerUnsupportedError(_UNSUPPORTED_PC)

        def cancel(self) -> None:
            """건 시각을 거둡니다."""
            if self._handle is None:
                return
            if not _kernel32.CancelWaitableTimer(self._handle):
                raise _last_error()

    class WindowsAwakeLock:
        """Windows에 이 스레드가 PC를 쓰고 있다고 알려 잠들지 않게 하는 구현."""

        def hold(self, level: AwakeLevel) -> None:
            """붙드는 정도를 바꿉니다."""
            if not _kernel32.SetThreadExecutionState(execution_state(level)):
                raise _last_error()
