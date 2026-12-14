"""
@file test_windows_setup.py
@description 로그온 작업과 깨우기 타이머의 어댑터와 단계를 가짜 실행기로 확인합니다(DEP-INST-02, 03).
@module deploy.tests.test_windows_setup

실제 schtasks와 powercfg는 Windows에만 있으므로, 여기서는 부르는 명령과 읽는 방법만 확인합니다.
"""

from collections.abc import Sequence
from pathlib import Path
from xml.etree import ElementTree

from deploy.step import StepStatus
from deploy.steps.windows_setup import AutostartStep, WakeTimerStep
from deploy.tests.fakes import FakeRunner, failed, ok
from shared.system.commands import CommandResult
from shared.system.power_config import (
    WakeTimerSetting,
    WindowsPowerConfig,
    parse_wake_timer_setting,
)
from shared.system.task_scheduler import (
    FRIDAY_TASK_NAME,
    LogonTask,
    WindowsTaskScheduler,
    build_friday_logon_task,
    build_task_xml,
    current_windows_user,
    read_task_action,
)

_NAMESPACE = "{http://schemas.microsoft.com/windows/2004/02/mit/task}"
_TASK = LogonTask(
    name="FRIDAY",
    description="프라이데이 <시작> & 감시",
    user="DESKTOP-1\\tester",
    command="C:\\friday\\.venv\\Scripts\\python.exe",
    arguments="-m scheduler",
    working_directory="C:\\friday",
)

# 영어 Windows의 `powercfg /query SCHEME_CURRENT SUB_SLEEP RTCWAKE` 출력.
_POWERCFG_ENGLISH = """Power Scheme GUID: 381b4222-f694-41f0-9685-ff5bb260df2e  (Balanced)
  Subgroup GUID: 238c9fa8-0aad-41ed-83f4-97be242c8f20  (Sleep)
    GUID Alias: SUB_SLEEP
    Power Setting GUID: bd3b718a-0680-4d9d-8ab2-e1d2b4ac806d  (Allow wake timers)
      GUID Alias: RTCWAKE
      Possible Setting Index: 000
      Possible Setting Friendly Name: Disable
      Possible Setting Index: 001
      Possible Setting Friendly Name: Enable
      Possible Setting Index: 002
      Possible Setting Friendly Name: Important Wake Timers Only
    Current AC Power Setting Index: 0x00000002
    Current DC Power Setting Index: 0x00000000
"""

# 한국어 Windows에서는 글이 다르고 값의 자리만 같습니다.
_POWERCFG_KOREAN = """전원 구성표 GUID: 381b4222-f694-41f0-9685-ff5bb260df2e  (균형 조정)
  하위 그룹 GUID: 238c9fa8-0aad-41ed-83f4-97be242c8f20  (절전)
    전원 설정 GUID: bd3b718a-0680-4d9d-8ab2-e1d2b4ac806d  (절전 모드 해제 타이머 허용)
      가능한 설정 색인: 001
      가능한 설정 이름: 사용
    현재 AC 전원 설정 색인: 0x00000001\r
    현재 DC 전원 설정 색인: 0x00000001\r
"""


def test_task_xml_runs_the_scheduler_from_the_repository_without_a_time_limit() -> None:
    root = ElementTree.fromstring(build_task_xml(_TASK))  # noqa: S314 - 여기서 만든 글입니다.

    def _text(path: str) -> str | None:
        return root.findtext("/".join(f"{_NAMESPACE}{part}" for part in path.split("/")))

    assert _text("Actions/Exec/Command") == _TASK.command
    assert _text("Actions/Exec/Arguments") == "-m scheduler"
    assert _text("Actions/Exec/WorkingDirectory") == "C:\\friday"
    assert _text("Triggers/LogonTrigger/UserId") == "DESKTOP-1\\tester"
    # 사용자의 화면에서, 보통 권한으로 돕니다.
    assert _text("Principals/Principal/LogonType") == "InteractiveToken"
    assert _text("Principals/Principal/RunLevel") == "LeastPrivilege"
    # 사흘 뒤에 끝내는 기본값과 배터리에서 시작하지 않는 기본값을 끕니다.
    assert _text("Settings/ExecutionTimeLimit") == "PT0S"
    assert _text("Settings/DisallowStartIfOnBatteries") == "false"
    assert _text("Settings/MultipleInstancesPolicy") == "IgnoreNew"
    # 꺾쇠와 &가 든 설명도 깨지지 않습니다.
    assert _text("RegistrationInfo/Description") == _TASK.description


def test_registered_task_action_is_read_back() -> None:
    assert read_task_action(build_task_xml(_TASK)) == (
        _TASK.command,
        "-m scheduler",
        "C:\\friday",
    )
    assert read_task_action("ERROR: The system cannot find the file specified.") is None


def test_logon_task_uses_the_running_python_and_the_logged_on_user(tmp_path: Path) -> None:
    environment = {"USERNAME": "tester", "USERDOMAIN": "DESKTOP-1"}

    task = build_friday_logon_task(tmp_path, environment)

    assert task.name == FRIDAY_TASK_NAME
    assert task.user == "DESKTOP-1\\tester"
    assert task.arguments == "-m scheduler"
    assert task.working_directory == str(tmp_path)
    assert current_windows_user({"USERNAME": "solo"}) == "solo"


def test_logon_task_starts_the_installed_launcher_when_there_is_one(tmp_path: Path) -> None:
    # 설치 파일로 설치한 프라이데이는 실행 파일이 자기 위치를 환경변수로 알려 줍니다.
    environment = {
        "USERNAME": "tester",
        "FRIDAY_LAUNCHER_PATH": "C:\\Users\\tester\\AppData\\Local\\Programs\\Friday\\Friday.exe",
    }

    task = build_friday_logon_task(tmp_path, environment)

    assert task.command.endswith("Friday.exe")
    assert task.arguments == ""
    assert task.working_directory == "C:\\Users\\tester\\AppData\\Local\\Programs\\Friday"
    # 인자가 없는 작업은 인자의 줄 없이 적고, 다시 읽으면 빈 인자로 읽힙니다.
    xml = build_task_xml(task)
    assert "<Arguments>" not in xml
    assert read_task_action(xml) == (task.command, "", task.working_directory)


async def test_register_hands_schtasks_a_utf16_xml_file() -> None:
    seen: dict[str, str] = {}

    def _answer(argv: Sequence[str]) -> CommandResult:
        xml_path = Path(argv[argv.index("/XML") + 1])
        seen["xml"] = xml_path.read_text(encoding="utf-16")
        return ok("SUCCESS")

    runner = FakeRunner(answer=_answer)

    failure = await WindowsTaskScheduler(runner).register(_TASK)

    assert failure is None
    assert runner.calls[0][:4] == ["schtasks", "/Create", "/TN", "FRIDAY"]
    assert runner.calls[0][-1] == "/F"
    assert read_task_action(seen["xml"]) is not None


async def test_register_failure_returns_the_reason() -> None:
    runner = FakeRunner(answer=lambda argv: failed("ERROR: Access is denied."))

    assert await WindowsTaskScheduler(runner).register(_TASK) == "ERROR: Access is denied."


async def test_autostart_registers_when_the_task_is_missing() -> None:
    def _answer(argv: Sequence[str]) -> CommandResult:
        return failed("ERROR: cannot find") if "/Query" in argv else ok()

    runner = FakeRunner(answer=_answer)
    step = AutostartStep(scheduler=WindowsTaskScheduler(runner), task=_TASK, is_windows=True)

    assert (await step.check()).status is StepStatus.ACTION
    result = await step.apply()

    assert result.status is StepStatus.DONE
    assert any("/Create" in call for call in runner.calls)
    # 자동 로그인은 따로 켜야 한다고 알려 줍니다.
    assert any("자동 로그인" in hint for hint in result.hints)


async def test_autostart_passes_when_the_task_points_here() -> None:
    # 작업 스케줄러가 돌려주는 경로는 대소문자가 다를 수 있습니다.
    registered = build_task_xml(_TASK).replace("C:\\friday", "c:\\Friday")
    runner = FakeRunner(answer=lambda argv: ok(registered))
    step = AutostartStep(scheduler=WindowsTaskScheduler(runner), task=_TASK, is_windows=True)

    assert (await step.check()).status is StepStatus.OK


async def test_autostart_notices_a_task_left_by_another_copy() -> None:
    other = build_task_xml(_TASK).replace("C:\\friday", "D:\\old-friday")
    runner = FakeRunner(answer=lambda argv: ok(other))
    step = AutostartStep(scheduler=WindowsTaskScheduler(runner), task=_TASK, is_windows=True)

    result = await step.check()

    assert result.status is StepStatus.ACTION
    assert "다른 위치" in result.detail


async def test_windows_only_steps_are_skipped_elsewhere() -> None:
    runner = FakeRunner()
    autostart = AutostartStep(scheduler=WindowsTaskScheduler(runner), task=_TASK, is_windows=False)
    wake = WakeTimerStep(power=WindowsPowerConfig(runner), is_windows=False)

    assert (await autostart.apply()).status is StepStatus.SKIPPED
    assert (await wake.apply()).status is StepStatus.SKIPPED
    assert runner.calls == []


def test_wake_timer_values_are_read_by_position_not_by_language() -> None:
    assert parse_wake_timer_setting(_POWERCFG_ENGLISH) == WakeTimerSetting(on_ac=2, on_battery=0)
    korean = parse_wake_timer_setting(_POWERCFG_KOREAN)
    assert korean is not None and korean.is_enabled
    assert parse_wake_timer_setting("Invalid Parameters") is None


async def test_wake_timers_are_enabled_for_both_power_sources() -> None:
    state = {"output": _POWERCFG_ENGLISH}

    def _answer(argv: Sequence[str]) -> CommandResult:
        if "/setactive" in argv:
            state["output"] = _POWERCFG_KOREAN
        return ok(state["output"]) if "/query" in argv else ok()

    runner = FakeRunner(answer=_answer)
    step = WakeTimerStep(power=WindowsPowerConfig(runner), is_windows=True)

    assert (await step.check()).status is StepStatus.ACTION
    result = await step.apply()

    assert result.status is StepStatus.DONE
    changes = [call for call in runner.calls if "/query" not in call]
    assert changes == [
        ["powercfg", "/setacvalueindex", "SCHEME_CURRENT", "SUB_SLEEP", "RTCWAKE", "1"],
        ["powercfg", "/setdcvalueindex", "SCHEME_CURRENT", "SUB_SLEEP", "RTCWAKE", "1"],
        ["powercfg", "/setactive", "SCHEME_CURRENT"],
    ]


async def test_a_refused_power_change_tells_how_to_do_it_by_hand() -> None:
    def _answer(argv: Sequence[str]) -> CommandResult:
        return ok(_POWERCFG_ENGLISH) if "/query" in argv else failed("Access denied")

    step = WakeTimerStep(power=WindowsPowerConfig(FakeRunner(answer=_answer)), is_windows=True)

    result = await step.apply()

    assert result.status is StepStatus.FAILED
    assert "Access denied" in result.detail
    assert any("절전 모드 해제 타이머 허용" in hint for hint in result.hints)
