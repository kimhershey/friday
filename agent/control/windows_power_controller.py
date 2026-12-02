"""
@file windows_power_controller.py
@description PC 제어와 조회(HST-CTL-05) — Windows에서 화면 잠금, 절전, 최대 절전, 종료, 재시작을 합니다(PW-01).
@module agent.control.windows_power_controller

Windows에서만 씁니다. 다른 운영체제에서는 이 모듈에 구현이 없습니다(`build_power_controller`가 None을 내줌).
- 종료와 재시작은 Windows의 shutdown 명령으로 합니다. 프로그램을 강제로 닫는 인자(/f)는 쓰지 않습니다(PW-06).
- 절전과 최대 절전은 깨우기 타이머를 막지 않고 들어갑니다(알람이 PC를 깨울 수 있게, SC-05).
"""

import sys

from agent.control.ports import PowerController
from shared.protocol.host_control import PowerAction

# 종료와 재시작에 쓰는 shutdown 명령의 인자. 기다리는 시간은 호스트 에이전트가 따로 두므로 0입니다.
_SHUTDOWN_ARGUMENTS = {
    PowerAction.SHUTDOWN: ("/s", "/t", "0"),
    PowerAction.RESTART: ("/r", "/t", "0"),
}
_SHUTDOWN_COMMAND = "shutdown.exe"
_SHUTDOWN_SECONDS = 20.0


def shutdown_arguments(action: PowerAction) -> tuple[str, ...]:
    """
    종료나 재시작에 쓰는 shutdown 명령의 인자를 내줍니다.

    @param action: 종료 또는 재시작
    @returns: 인자. 프로그램을 강제로 닫는 인자는 들어 있지 않습니다.
    @raises ValueError: shutdown 명령으로 하지 않는 동작일 때
    """
    arguments = _SHUTDOWN_ARGUMENTS.get(action)
    if arguments is None:
        raise ValueError(f"shutdown 명령으로 하지 않는 동작입니다: {action.value}")
    return arguments


def build_power_controller() -> PowerController | None:
    """
    이 운영체제에서 전원 동작을 하는 구현을 만듭니다.

    @returns: Windows면 구현, 그 밖이면 None(전원 명령을 받지 않음)
    """
    # 운영체제를 가르는 갈래는 둘 다 적어야 타입 검사가 양쪽 운영체제에서 통과합니다.
    if sys.platform == "win32":
        return WindowsPowerController()
    else:
        return None


if sys.platform == "win32":
    import ctypes
    import shutil
    import subprocess
    from ctypes import wintypes

    _TOKEN_ADJUST_PRIVILEGES = 0x0020
    _TOKEN_QUERY = 0x0008
    _SE_PRIVILEGE_ENABLED = 0x0002
    _SHUTDOWN_PRIVILEGE = "SeShutdownPrivilege"

    class _Luid(ctypes.Structure):
        _fields_ = (("LowPart", wintypes.DWORD), ("HighPart", wintypes.LONG))

    class _LuidAndAttributes(ctypes.Structure):
        _fields_ = (("Luid", _Luid), ("Attributes", wintypes.DWORD))

    class _TokenPrivileges(ctypes.Structure):
        _fields_ = (("PrivilegeCount", wintypes.DWORD), ("Privileges", _LuidAndAttributes * 1))

    _user32 = ctypes.WinDLL("user32", use_last_error=True)
    _kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)
    _powrprof = ctypes.WinDLL("powrprof", use_last_error=True)

    _user32.LockWorkStation.argtypes = []
    _user32.LockWorkStation.restype = wintypes.BOOL
    _kernel32.GetCurrentProcess.argtypes = []
    _kernel32.GetCurrentProcess.restype = wintypes.HANDLE
    _kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    _kernel32.CloseHandle.restype = wintypes.BOOL
    _advapi32.OpenProcessToken.argtypes = [
        wintypes.HANDLE,
        wintypes.DWORD,
        ctypes.POINTER(wintypes.HANDLE),
    ]
    _advapi32.OpenProcessToken.restype = wintypes.BOOL
    _advapi32.LookupPrivilegeValueW.argtypes = [
        wintypes.LPCWSTR,
        wintypes.LPCWSTR,
        ctypes.POINTER(_Luid),
    ]
    _advapi32.LookupPrivilegeValueW.restype = wintypes.BOOL
    _advapi32.AdjustTokenPrivileges.argtypes = [
        wintypes.HANDLE,
        wintypes.BOOL,
        ctypes.POINTER(_TokenPrivileges),
        wintypes.DWORD,
        ctypes.c_void_p,
        ctypes.c_void_p,
    ]
    _advapi32.AdjustTokenPrivileges.restype = wintypes.BOOL
    _powrprof.SetSuspendState.argtypes = [wintypes.BOOLEAN, wintypes.BOOLEAN, wintypes.BOOLEAN]
    _powrprof.SetSuspendState.restype = wintypes.BOOLEAN
    _powrprof.IsPwrSuspendAllowed.argtypes = []
    _powrprof.IsPwrSuspendAllowed.restype = wintypes.BOOLEAN
    _powrprof.IsPwrHibernateAllowed.argtypes = []
    _powrprof.IsPwrHibernateAllowed.restype = wintypes.BOOLEAN

    def _last_error() -> OSError:
        return ctypes.WinError(ctypes.get_last_error())

    def _enable_shutdown_privilege() -> None:
        """
        이 프로세스가 PC를 재울 수 있게 종료 권한을 켭니다.

        @raises OSError: 권한을 켜지 못했을 때
        """
        token = wintypes.HANDLE()
        access = _TOKEN_ADJUST_PRIVILEGES | _TOKEN_QUERY
        if not _advapi32.OpenProcessToken(
            _kernel32.GetCurrentProcess(), access, ctypes.byref(token)
        ):
            raise _last_error()
        try:
            luid = _Luid()
            if not _advapi32.LookupPrivilegeValueW(None, _SHUTDOWN_PRIVILEGE, ctypes.byref(luid)):
                raise _last_error()
            privileges = _TokenPrivileges()
            privileges.PrivilegeCount = 1
            privileges.Privileges[0].Luid = luid
            privileges.Privileges[0].Attributes = _SE_PRIVILEGE_ENABLED
            if not _advapi32.AdjustTokenPrivileges(
                token, False, ctypes.byref(privileges), 0, None, None
            ):
                raise _last_error()
        finally:
            _kernel32.CloseHandle(token)

    def _suspend(*, hibernate: bool) -> None:
        """
        PC를 절전이나 최대 절전으로 보냅니다. PC가 깨어난 뒤에 돌아옵니다.

        @raises OSError: Windows가 들어가지 못하게 했을 때
        """
        _enable_shutdown_privilege()
        # 강제로 들어가지 않고(프로그램에 알림), 깨우기 타이머를 막지 않습니다.
        if not _powrprof.SetSuspendState(hibernate, False, False):
            raise _last_error()

    def _run_shutdown(action: PowerAction) -> None:
        """
        shutdown 명령으로 종료나 재시작을 시작합니다.

        @raises OSError: 명령이 없거나, 시간 안에 끝나지 않았거나, 실패로 끝났을 때
        """
        executable = shutil.which(_SHUTDOWN_COMMAND)
        if executable is None:
            raise OSError("shutdown 명령을 찾지 못했습니다.")
        try:
            completed = subprocess.run(  # noqa: S603 - 실행 파일과 인자가 모두 고정입니다.
                [executable, *shutdown_arguments(action)],
                capture_output=True,
                timeout=_SHUTDOWN_SECONDS,
                check=False,
                creationflags=subprocess.CREATE_NO_WINDOW,
            )
        except subprocess.TimeoutExpired as error:
            raise OSError("shutdown 명령이 시간 안에 끝나지 않았습니다.") from error
        if completed.returncode != 0:
            raise OSError(f"shutdown 명령이 실패했습니다(종료 코드 {completed.returncode}).")

    class WindowsPowerController:
        """Windows의 전원 동작을 맡는 구현."""

        def supports(self, action: PowerAction) -> bool:
            """절전과 최대 절전은 이 PC의 전원 설정이 허용하는지 봅니다."""
            if action is PowerAction.SLEEP:
                return bool(_powrprof.IsPwrSuspendAllowed())
            if action is PowerAction.HIBERNATE:
                return bool(_powrprof.IsPwrHibernateAllowed())
            return True

        def perform(self, action: PowerAction) -> None:
            """전원 동작을 합니다. 프로그램을 강제로 닫지 않습니다."""
            if action is PowerAction.LOCK:
                if not _user32.LockWorkStation():
                    raise _last_error()
                return
            if action is PowerAction.SLEEP:
                _suspend(hibernate=False)
                return
            if action is PowerAction.HIBERNATE:
                _suspend(hibernate=True)
                return
            _run_shutdown(action)
