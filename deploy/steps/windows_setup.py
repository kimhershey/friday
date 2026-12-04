"""
@file windows_setup.py
@description 설치(DEP-INST-02, 03) — 로그온하면 프라이데이를 시작하게 하는 단계와, PC를 깨우는 타이머를 허용하는 단계입니다.
@module deploy.steps.windows_setup

두 단계 모두 Windows에서만 뜻이 있고, 고를 수 있는 설치 항목입니다.
"""

from pathlib import PureWindowsPath
from typing import Protocol

from deploy.step import StepResult, StepStatus
from deploy.windows.power_config import WakeTimerSetting
from deploy.windows.task_scheduler import LogonTask

_NOT_WINDOWS = StepResult(StepStatus.SKIPPED, "Windows에서만 하는 단계입니다.")


class TaskScheduler(Protocol):
    """작업 스케줄러에 시키는 일의 약속."""

    async def read_action(self, name: str) -> tuple[str, str, str] | None: ...

    async def register(self, task: LogonTask) -> str | None: ...


class PowerConfig(Protocol):
    """전원 설정에 시키는 일의 약속."""

    async def read_wake_timers(self) -> WakeTimerSetting | None: ...

    async def enable_wake_timers(self) -> str | None: ...


def _same_path(left: str, right: str) -> bool:
    """Windows의 경로 둘이 같은 곳인지 봅니다(대소문자와 구분 기호를 가리지 않음)."""
    return PureWindowsPath(left.strip('"')) == PureWindowsPath(right.strip('"'))


class AutostartStep:
    """
    로그온하면 작업 실행기를 띄우는 작업을 등록하는 단계(PW-05).

    작업 실행기가 뜨면 나머지 실행 단위는 작업 실행기가 띄우고 지켜봅니다.

    @param scheduler: 작업 스케줄러 어댑터
    @param task: 등록할 작업
    @param is_windows: 지금 PC가 Windows인지
    """

    id = "autostart"
    title = "PC가 켜지면 자동으로 시작(로그온 작업)"
    optional = True

    def __init__(self, *, scheduler: TaskScheduler, task: LogonTask, is_windows: bool) -> None:
        self._scheduler = scheduler
        self._task = task
        self._is_windows = is_windows

    async def check(self) -> StepResult:
        """작업이 등록되어 있고, 이 저장소의 작업 실행기를 띄우는지 봅니다."""
        if not self._is_windows:
            return _NOT_WINDOWS
        action = await self._scheduler.read_action(self._task.name)
        if action is None:
            return StepResult(StepStatus.ACTION, f"로그온 작업({self._task.name})이 없습니다.")

        command, arguments, working_directory = action
        points_here = (
            _same_path(command, self._task.command)
            and arguments == self._task.arguments
            and _same_path(working_directory, self._task.working_directory)
        )
        if not points_here:
            return StepResult(
                StepStatus.ACTION, f"로그온 작업({self._task.name})이 다른 위치를 가리킵니다."
            )
        return StepResult(StepStatus.OK, f"로그온 작업({self._task.name})이 등록되어 있습니다.")

    async def apply(self) -> StepResult:
        """작업을 등록합니다. 같은 이름의 작업은 바꿉니다."""
        if not self._is_windows:
            return _NOT_WINDOWS
        failure = await self._scheduler.register(self._task)
        if failure is not None:
            return StepResult(
                StepStatus.FAILED,
                f"로그온 작업을 등록하지 못했습니다.\n{failure}",
                hints=("권한이 모자라면 관리자 권한의 PowerShell에서 다시 실행하세요.",),
            )
        return StepResult(
            StepStatus.DONE,
            f"로그온 작업({self._task.name})을 등록했습니다.",
            hints=(
                "PC를 켰을 때 로그온까지 저절로 되게 하려면 Windows의 자동 로그인을 따로 켜야 합니다(docs/install.md).",
            ),
        )


class WakeTimerStep:
    """
    전원 설정의 "절전 모드 해제 타이머 허용"을 "사용"으로 맞추는 단계(PW-03).

    @param power: 전원 설정 어댑터
    @param is_windows: 지금 PC가 Windows인지
    """

    id = "power"
    title = "PC를 깨우는 타이머 허용(전원 설정)"
    optional = True

    def __init__(self, *, power: PowerConfig, is_windows: bool) -> None:
        self._power = power
        self._is_windows = is_windows

    async def check(self) -> StepResult:
        """지금 전원 관리 옵션에서 깨우기 타이머가 "사용"인지 봅니다."""
        if not self._is_windows:
            return _NOT_WINDOWS
        setting = await self._power.read_wake_timers()
        if setting is None:
            return StepResult(
                StepStatus.ACTION,
                "깨우기 타이머 설정을 읽지 못했습니다.",
                hints=("제어판의 전원 옵션에서 '절전 모드 해제 타이머 허용'을 '사용'으로 두세요.",),
            )
        if not setting.is_enabled:
            return StepResult(
                StepStatus.ACTION,
                "깨우기 타이머가 '사용'이 아닙니다. 잠든 PC를 예약 시각에 깨우지 못합니다.",
            )
        return StepResult(StepStatus.OK, "깨우기 타이머가 '사용'입니다.")

    async def apply(self) -> StepResult:
        """깨우기 타이머를 "사용"으로 바꾸고 다시 읽어 확인합니다."""
        if not self._is_windows:
            return _NOT_WINDOWS
        failure = await self._power.enable_wake_timers()
        if failure is not None:
            return StepResult(
                StepStatus.FAILED,
                f"전원 설정을 바꾸지 못했습니다.\n{failure}",
                hints=("제어판의 전원 옵션에서 '절전 모드 해제 타이머 허용'을 '사용'으로 두세요.",),
            )
        confirmed = await self.check()
        if confirmed.status is not StepStatus.OK:
            return confirmed
        return StepResult(StepStatus.DONE, "깨우기 타이머를 '사용'으로 바꿨습니다.")
