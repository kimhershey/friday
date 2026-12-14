"""
@file task_scheduler.py
@description 공용 기반 — Windows의 작업 스케줄러에 로그온 작업을 등록하고 지우는 어댑터입니다(DEP-INST-02, PW-05).
@module shared.system.task_scheduler

설치 단계와 호스트 에이전트(첫 설정 화면의 자동 시작 단계)가 함께 씁니다. 두 쪽이 같은 작업을 보도록,
프라이데이의 로그온 작업을 만드는 함수도 여기에 둡니다.

작업은 XML 정의로 등록합니다. 명령줄 옵션만으로는 일할 폴더를 정할 수 없고, 사흘 뒤에 작업을
끝내는 기본값과 배터리로 돌 때 시작하지 않는 기본값을 끌 수 없기 때문입니다.
schtasks를 부르는 곳은 여기 하나입니다.
"""

import getpass
import sys
import tempfile
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path, PureWindowsPath
from xml.etree import ElementTree
from xml.sax.saxutils import escape

from shared.config.paths import LAUNCHER_PATH_VARIABLE
from shared.system.commands import CommandRunner

_PROGRAM = "schtasks"

# 프라이데이의 로그온 작업. 작업 실행기를 띄우면 나머지 실행 단위는 작업 실행기가 띄웁니다.
FRIDAY_TASK_NAME = "FRIDAY"
_FRIDAY_TASK_DESCRIPTION = "로그온하면 프라이데이의 작업 실행기를 띄웁니다."
_SCHEDULER_ARGUMENTS = "-m scheduler"
_XML_ENCODING = "utf-16"
_NAMESPACE = "{http://schemas.microsoft.com/windows/2004/02/mit/task}"

_TASK_TEMPLATE = """<?xml version="1.0" encoding="UTF-16"?>
<Task version="1.2" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">
  <RegistrationInfo>
    <Description>{description}</Description>
  </RegistrationInfo>
  <Triggers>
    <LogonTrigger>
      <Enabled>true</Enabled>
      <UserId>{user}</UserId>
    </LogonTrigger>
  </Triggers>
  <Principals>
    <Principal id="Author">
      <UserId>{user}</UserId>
      <LogonType>InteractiveToken</LogonType>
      <RunLevel>LeastPrivilege</RunLevel>
    </Principal>
  </Principals>
  <Settings>
    <MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy>
    <DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>
    <StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>
    <AllowHardTerminate>true</AllowHardTerminate>
    <StartWhenAvailable>true</StartWhenAvailable>
    <RunOnlyIfNetworkAvailable>false</RunOnlyIfNetworkAvailable>
    <AllowStartOnDemand>true</AllowStartOnDemand>
    <Enabled>true</Enabled>
    <Hidden>false</Hidden>
    <ExecutionTimeLimit>PT0S</ExecutionTimeLimit>
  </Settings>
  <Actions Context="Author">
    <Exec>
      <Command>{command}</Command>{arguments_element}
      <WorkingDirectory>{working_directory}</WorkingDirectory>
    </Exec>
  </Actions>
</Task>
"""


@dataclass(frozen=True)
class LogonTask:
    """
    로그온하면 시작하는 작업 하나.

    @param name: 작업 스케줄러에 보이는 이름
    @param description: 작업의 설명
    @param user: 로그온하면 작업을 시작할 Windows 계정(`PC이름\\계정`)
    @param command: 실행할 프로그램의 위치
    @param arguments: 프로그램에 넘길 인자
    @param working_directory: 일할 폴더(저장소 루트)
    """

    name: str
    description: str
    user: str
    command: str
    arguments: str
    working_directory: str


def current_windows_user(environment: Mapping[str, str]) -> str:
    """
    지금 로그온한 Windows 계정을 `PC이름\\계정`의 꼴로 만듭니다.

    @param environment: 환경변수
    @returns: 작업 스케줄러에 적을 계정
    """
    name = environment.get("USERNAME") or getpass.getuser()
    domain = environment.get("USERDOMAIN")
    return f"{domain}\\{name}" if domain else name


def build_friday_logon_task(project_root: Path, environment: Mapping[str, str]) -> LogonTask:
    """
    로그온하면 프라이데이를 띄우는 작업을 만듭니다.

    설치 파일로 설치한 프라이데이는 실행 파일(`Friday.exe`)을 띄웁니다. 실행 파일이 데이터 폴더와 런타임
    폴더를 알려 주고 내장 DB를 준비하기 때문입니다. 저장소를 받아 그대로 돌릴 때는 지금 돌고 있는
    Python으로 작업 실행기를 띄웁니다.

    @param project_root: 저장소 루트
    @param environment: 환경변수
    @returns: 등록할 작업
    """
    launcher = environment.get(LAUNCHER_PATH_VARIABLE, "").strip()
    if launcher:
        return LogonTask(
            name=FRIDAY_TASK_NAME,
            description=_FRIDAY_TASK_DESCRIPTION,
            user=current_windows_user(environment),
            command=launcher,
            arguments="",
            working_directory=str(PureWindowsPath(launcher).parent),
        )
    return LogonTask(
        name=FRIDAY_TASK_NAME,
        description=_FRIDAY_TASK_DESCRIPTION,
        user=current_windows_user(environment),
        command=sys.executable,
        arguments=_SCHEDULER_ARGUMENTS,
        working_directory=str(project_root),
    )


def same_windows_path(left: str, right: str) -> bool:
    """Windows의 경로 둘이 같은 곳인지 봅니다(대소문자와 구분 기호를 가리지 않음)."""
    return PureWindowsPath(left.strip('"')) == PureWindowsPath(right.strip('"'))


def points_to(action: tuple[str, str, str], task: LogonTask) -> bool:
    """
    등록된 작업이 그 작업과 같은 프로그램을 같은 폴더에서 띄우는지 봅니다.

    @param action: 등록된 작업의 (프로그램, 인자, 일할 폴더)
    @param task: 견줄 작업
    @returns: 같으면 True
    """
    command, arguments, working_directory = action
    return (
        same_windows_path(command, task.command)
        and arguments == task.arguments
        and same_windows_path(working_directory, task.working_directory)
    )


def build_task_xml(task: LogonTask) -> str:
    """
    작업 스케줄러가 읽는 XML 정의를 만듭니다.

    사용자가 로그온해 있을 때만 그 사용자의 화면에서 돌고(마이크, 화면, 트레이를 쓰므로),
    시간 제한 없이 돌며, 이미 돌고 있으면 또 띄우지 않습니다.

    @param task: 등록할 작업
    @returns: XML 글
    """
    # 인자가 없으면 줄을 넣지 않습니다. 빈 줄은 작업 스케줄러가 받지 않을 수 있습니다.
    arguments_element = ""
    if task.arguments:
        arguments_element = f"\n      <Arguments>{escape(task.arguments)}</Arguments>"
    return _TASK_TEMPLATE.format(
        description=escape(task.description),
        user=escape(task.user),
        command=escape(task.command),
        arguments_element=arguments_element,
        working_directory=escape(task.working_directory),
    )


def read_task_action(xml_text: str) -> tuple[str, str, str] | None:
    """
    등록된 작업의 XML에서 실행할 프로그램, 인자, 일할 폴더를 읽습니다.

    @param xml_text: `schtasks /Query /XML`의 출력
    @returns: (프로그램, 인자, 일할 폴더). 읽지 못하면 None
    """
    try:
        root = ElementTree.fromstring(xml_text.strip())  # noqa: S314 - 이 PC의 작업 스케줄러가 준 글입니다.
    except ElementTree.ParseError:
        return None
    action = root.find(f"{_NAMESPACE}Actions/{_NAMESPACE}Exec")
    if action is None:
        return None
    command = action.findtext(f"{_NAMESPACE}Command", default="")
    arguments = action.findtext(f"{_NAMESPACE}Arguments", default="")
    working_directory = action.findtext(f"{_NAMESPACE}WorkingDirectory", default="")
    return command.strip(), arguments.strip(), working_directory.strip()


class WindowsTaskScheduler:
    """
    schtasks로 작업을 읽고 등록하는 구현.

    @param runner: 바깥 프로그램을 부르는 실행기
    """

    def __init__(self, runner: CommandRunner) -> None:
        self._runner = runner

    async def read_action(self, name: str) -> tuple[str, str, str] | None:
        """
        등록된 작업이 무엇을 실행하는지 읽습니다.

        @param name: 작업의 이름
        @returns: (프로그램, 인자, 일할 폴더). 작업이 없으면 None
        """
        result = await self._runner.run([_PROGRAM, "/Query", "/TN", name, "/XML"])
        if not result.succeeded:
            return None
        return read_task_action(result.output)

    async def register(self, task: LogonTask) -> str | None:
        """
        작업을 등록합니다. 같은 이름의 작업이 있으면 바꿉니다.

        @param task: 등록할 작업
        @returns: 실패한 까닭. 성공이면 None
        """
        with tempfile.TemporaryDirectory(prefix="friday-task-") as folder:
            # schtasks는 UTF-16으로 적은 XML을 읽습니다.
            xml_path = Path(folder) / "task.xml"
            xml_path.write_text(build_task_xml(task), encoding=_XML_ENCODING)
            result = await self._runner.run(
                [_PROGRAM, "/Create", "/TN", task.name, "/XML", str(xml_path), "/F"]
            )
        if result.succeeded:
            return None
        return result.tail() or "schtasks가 실패했습니다."

    async def delete(self, name: str) -> str | None:
        """
        작업을 지웁니다.

        @param name: 작업의 이름
        @returns: 실패한 까닭. 성공이면 None
        """
        result = await self._runner.run([_PROGRAM, "/Delete", "/TN", name, "/F"])
        if result.succeeded:
            return None
        return result.tail() or "schtasks가 실패했습니다."
