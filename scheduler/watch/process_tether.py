"""
@file process_tether.py
@description 프로세스 감시(SCH-WATCH) — 작업 실행기가 띄운 프로세스를 작업 실행기와 함께 끝나게 묶습니다.
@module scheduler.watch.process_tether

작업 실행기가 스스로 내릴 때는 띄운 프로세스를 차례로 내립니다. 그러나 콘솔 창이 닫히거나 강제로
끝나면 그럴 틈이 없어, 웹 서버(node)나 추론 서버가 주인 없이 남아 포트와 GPU 메모리를 쥡니다.
그러면 다음에 켠 작업 실행기의 웹 서버가 "포트 사용 중"으로 거듭 실패해 화면이 뜨지 않습니다.

Windows에서는 작업 개체(Job Object)에 "핸들이 모두 닫히면 안의 프로세스를 끝냄"을 걸고, 띄운
프로세스를 바로 넣습니다. 작업 실행기가 어떻게 끝나든 운영체제가 핸들을 닫으므로 함께 끝납니다.
그 프로세스가 다시 띄운 프로세스(호스트 에이전트가 열어 준 메모장, 크롬 등)는 묶지 않습니다
(조용한 이탈 허용). 사용자의 프로그램까지 닫으면 안 되기 때문입니다.
"""

import logging
import sys
from typing import Protocol

logger = logging.getLogger(__name__)


class ProcessTether(Protocol):
    """띄운 프로세스를 작업 실행기의 수명에 묶는 약속."""

    def attach(self, pid: int) -> None:
        """
        프로세스를 묶습니다. 묶지 못해도 프로세스는 그대로 둡니다.

        @param pid: 방금 띄운 프로세스의 식별 값
        """
        ...


class NoTether:
    """묶을 방법이 없는 운영체제에서 쓰는 구현. 아무 일도 하지 않습니다."""

    def attach(self, pid: int) -> None:
        return None


def build_process_tether() -> ProcessTether:
    """
    이 운영체제의 묶개를 만듭니다.

    @returns: Windows면 작업 개체 구현, 그 밖이면 아무 일도 하지 않는 구현
    """
    if sys.platform == "win32":
        try:
            return WindowsJobTether()
        except OSError as error:
            logger.warning("작업 개체를 만들지 못해 띄운 프로세스를 묶지 않습니다: %s", error)
    return NoTether()


if sys.platform == "win32":
    import ctypes
    from ctypes import wintypes

    _JOB_OBJECT_EXTENDED_LIMIT_INFORMATION_CLASS = 9
    _JOB_OBJECT_LIMIT_SILENT_BREAKAWAY_OK = 0x00001000
    _JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE = 0x00002000
    _PROCESS_SET_QUOTA = 0x0100
    _PROCESS_TERMINATE = 0x0001

    class _IoCounters(ctypes.Structure):
        _fields_ = [
            ("ReadOperationCount", ctypes.c_ulonglong),
            ("WriteOperationCount", ctypes.c_ulonglong),
            ("OtherOperationCount", ctypes.c_ulonglong),
            ("ReadTransferCount", ctypes.c_ulonglong),
            ("WriteTransferCount", ctypes.c_ulonglong),
            ("OtherTransferCount", ctypes.c_ulonglong),
        ]

    class _BasicLimitInformation(ctypes.Structure):
        _fields_ = [
            ("PerProcessUserTimeLimit", wintypes.LARGE_INTEGER),
            ("PerJobUserTimeLimit", wintypes.LARGE_INTEGER),
            ("LimitFlags", wintypes.DWORD),
            ("MinimumWorkingSetSize", ctypes.c_size_t),
            ("MaximumWorkingSetSize", ctypes.c_size_t),
            ("ActiveProcessLimit", wintypes.DWORD),
            ("Affinity", ctypes.c_size_t),
            ("PriorityClass", wintypes.DWORD),
            ("SchedulingClass", wintypes.DWORD),
        ]

    class _ExtendedLimitInformation(ctypes.Structure):
        _fields_ = [
            ("BasicLimitInformation", _BasicLimitInformation),
            ("IoInfo", _IoCounters),
            ("ProcessMemoryLimit", ctypes.c_size_t),
            ("JobMemoryLimit", ctypes.c_size_t),
            ("PeakProcessMemoryUsed", ctypes.c_size_t),
            ("PeakJobMemoryUsed", ctypes.c_size_t),
        ]

    _kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _kernel32.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
    _kernel32.CreateJobObjectW.restype = wintypes.HANDLE
    _kernel32.SetInformationJobObject.argtypes = [
        wintypes.HANDLE,
        ctypes.c_int,
        ctypes.c_void_p,
        wintypes.DWORD,
    ]
    _kernel32.SetInformationJobObject.restype = wintypes.BOOL
    _kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    _kernel32.OpenProcess.restype = wintypes.HANDLE
    _kernel32.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
    _kernel32.AssignProcessToJobObject.restype = wintypes.BOOL
    _kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    _kernel32.CloseHandle.restype = wintypes.BOOL

    def _last_error() -> OSError:
        return ctypes.WinError(ctypes.get_last_error())

    class WindowsJobTether:
        """
        Windows 작업 개체로 묶는 구현.

        작업 개체의 핸들은 닫지 않고 작업 실행기가 끝날 때까지 들고 있습니다. 닫는 순간 묶인
        프로세스가 모두 끝나기 때문입니다.
        """

        def __init__(self) -> None:
            handle = _kernel32.CreateJobObjectW(None, None)
            if not handle:
                raise _last_error()
            limits = _ExtendedLimitInformation()
            limits.BasicLimitInformation.LimitFlags = (
                _JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE | _JOB_OBJECT_LIMIT_SILENT_BREAKAWAY_OK
            )
            if not _kernel32.SetInformationJobObject(
                handle,
                _JOB_OBJECT_EXTENDED_LIMIT_INFORMATION_CLASS,
                ctypes.byref(limits),
                ctypes.sizeof(limits),
            ):
                error = _last_error()
                _kernel32.CloseHandle(handle)
                raise error
            self._job = handle

        def attach(self, pid: int) -> None:
            process = _kernel32.OpenProcess(_PROCESS_SET_QUOTA | _PROCESS_TERMINATE, False, pid)
            if not process:
                logger.warning("띄운 프로세스를 묶지 못했습니다(pid=%d): %s", pid, _last_error())
                return
            try:
                if not _kernel32.AssignProcessToJobObject(self._job, process):
                    logger.warning(
                        "띄운 프로세스를 묶지 못했습니다(pid=%d): %s", pid, _last_error()
                    )
            finally:
                _kernel32.CloseHandle(process)
