"""
@file test_startup_control.py
@description 자동 시작 처리기(HST-CTL)가 로그온 작업과 깨우기 타이머의 상태를 알리고 바꾸는지 가짜 어댑터로 확인합니다.
@module agent.tests.test_startup_control

실제 schtasks, powercfg, 레지스트리는 Windows에만 있으므로 여기서는 처리기의 판단만 확인합니다.
"""

import pytest

from agent.control.ports import ControlError
from agent.control.startup_control import StartupControl, build_startup_control
from agent.control.windows_auto_login import is_enabled_value
from shared.protocol.host_control import ControlErrorCode, NoArguments
from shared.protocol.host_startup import StartupSetArguments, SwitchState
from shared.system.power_config import WakeTimerSetting
from shared.system.task_scheduler import LogonTask

_TASK = LogonTask(
    name="FRIDAY",
    description="시험용 작업",
    user="DESKTOP-1\\tester",
    command="C:\\friday\\.venv\\Scripts\\python.exe",
    arguments="-m scheduler",
    working_directory="C:\\friday",
)
_HERE = (_TASK.command, _TASK.arguments, _TASK.working_directory)


class _Scheduler:
    """등록된 작업 하나를 기억하는 가짜 작업 스케줄러."""

    def __init__(self, action: tuple[str, str, str] | None = None) -> None:
        self.action = action
        self.failure: str | None = None

    async def read_action(self, name: str) -> tuple[str, str, str] | None:
        return self.action

    async def register(self, task: LogonTask) -> str | None:
        if self.failure is None:
            self.action = (task.command, task.arguments, task.working_directory)
        return self.failure

    async def delete(self, name: str) -> str | None:
        if self.failure is None:
            self.action = None
        return self.failure


class _Power:
    """깨우기 타이머의 값을 기억하는 가짜 전원 설정."""

    def __init__(self, setting: WakeTimerSetting | None) -> None:
        self.setting = setting
        self.failure: str | None = None

    async def read_wake_timers(self) -> WakeTimerSetting | None:
        return self.setting

    async def enable_wake_timers(self) -> str | None:
        if self.failure is None:
            self.setting = WakeTimerSetting(on_ac=1, on_battery=1)
        return self.failure

    async def disable_wake_timers(self) -> str | None:
        if self.failure is None:
            self.setting = WakeTimerSetting(on_ac=0, on_battery=0)
        return self.failure


class _AutoLogin:
    def __init__(self, value: bool | None) -> None:
        self._value = value

    def read(self) -> bool | None:
        return self._value


def _control(
    *,
    action: tuple[str, str, str] | None = None,
    setting: WakeTimerSetting | None = None,
    auto_login: bool | None = False,
) -> tuple[StartupControl, _Scheduler, _Power]:
    scheduler = _Scheduler(action)
    power = _Power(setting)
    control = StartupControl(
        scheduler=scheduler, power=power, auto_login=_AutoLogin(auto_login), task=_TASK
    )
    return control, scheduler, power


async def test_status_reads_all_three_settings() -> None:
    control, _, _ = _control(
        action=_HERE, setting=WakeTimerSetting(on_ac=1, on_battery=1), auto_login=True
    )

    status = await control.status(NoArguments())

    assert (status.autostart, status.wake_timers, status.auto_login) == (
        SwitchState.ON,
        SwitchState.ON,
        SwitchState.ON,
    )


async def test_a_task_of_another_install_does_not_count() -> None:
    elsewhere = ("D:\\old\\.venv\\Scripts\\python.exe", "-m scheduler", "D:\\old")
    control, _, _ = _control(action=elsewhere)

    status = await control.status(NoArguments())

    assert status.autostart is SwitchState.OFF


async def test_paths_are_compared_the_windows_way() -> None:
    # 대소문자와 따옴표가 달라도 같은 자리입니다.
    same = ('"c:\\FRIDAY\\.venv\\scripts\\python.exe"', "-m scheduler", "c:\\friday")
    control, _, _ = _control(action=same)

    assert (await control.status(NoArguments())).autostart is SwitchState.ON


async def test_unreadable_settings_are_unknown() -> None:
    # 중요한 타이머만(2)은 "사용"이 아닙니다. 읽지 못한 것은 모른다고 답합니다.
    control, _, _ = _control(setting=None, auto_login=None)
    half, _, _ = _control(setting=WakeTimerSetting(on_ac=2, on_battery=1))

    status = await control.status(NoArguments())

    assert (status.wake_timers, status.auto_login) == (SwitchState.UNKNOWN, SwitchState.UNKNOWN)
    assert (await half.status(NoArguments())).wake_timers is SwitchState.OFF


async def test_autostart_is_registered_and_removed() -> None:
    control, scheduler, power = _control(setting=WakeTimerSetting(on_ac=2, on_battery=0))

    turned_on = await control.change(StartupSetArguments(autostart=True))
    assert turned_on.autostart is SwitchState.ON
    assert scheduler.action == _HERE
    # 적지 않은 깨우기 타이머는 건드리지 않습니다.
    assert power.setting == WakeTimerSetting(on_ac=2, on_battery=0)

    turned_off = await control.change(StartupSetArguments(autostart=False))
    assert turned_off.autostart is SwitchState.OFF
    assert scheduler.action is None


async def test_wake_timers_are_turned_on_and_off() -> None:
    control, scheduler, power = _control(action=_HERE, setting=WakeTimerSetting(2, 0))

    turned_on = await control.change(StartupSetArguments(wake_timers=True))
    assert turned_on.wake_timers is SwitchState.ON

    turned_off = await control.change(StartupSetArguments(wake_timers=False))
    assert turned_off.wake_timers is SwitchState.OFF
    assert power.setting == WakeTimerSetting(on_ac=0, on_battery=0)
    assert scheduler.action == _HERE


@pytest.mark.parametrize(
    "arguments", [StartupSetArguments(autostart=True), StartupSetArguments(wake_timers=True)]
)
async def test_a_refused_change_is_reported(arguments: StartupSetArguments) -> None:
    control, scheduler, power = _control()
    scheduler.failure = "ERROR: Access is denied."
    power.failure = "권한이 없습니다."

    with pytest.raises(ControlError) as raised:
        await control.change(arguments)

    assert raised.value.code is ControlErrorCode.FAILED
    # Windows가 낸 글은 그대로 옮기지 않습니다.
    assert "Access" not in raised.value.detail


def test_auto_login_is_on_only_for_the_text_one() -> None:
    assert is_enabled_value("1") is True
    assert is_enabled_value(" 1 ") is True
    assert is_enabled_value("0") is False
    assert is_enabled_value("") is False


def test_there_is_no_startup_control_outside_windows() -> None:
    assert build_startup_control() is None
