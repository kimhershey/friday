"""
@file app_tools.py
@description 내장 도구(SVC-BLT-02) — 프로그램을 이름으로 실행하고, 맨 앞으로 가져오고, 닫는 도구입니다(PC-01).
@module backend.app.tools.app_tools

이름은 사용자가 말한 그대로 호스트 에이전트에 넘깁니다. 호스트 에이전트가 설치 목록과 별칭에서 찾고,
맞는 것이 여럿이면 고르지 않고 후보를 돌려줍니다. 그러면 어느 것인지 사용자에게 묻습니다.
"""

from typing import Any

from pydantic import BaseModel

from backend.app.services.host_control_service import HostControlError, HostControlService
from backend.app.tools.base import (
    ActionSummary,
    GradeRaise,
    Tool,
    ToolContext,
    ToolError,
    ToolOutput,
    ToolSpec,
)
from shared.domain.tools import ExecutionLocation, PermissionGrade
from shared.protocol.host_control import (
    APP_NAME_MAX_CHARACTERS,
    COMMAND_APPS_CLOSE,
    COMMAND_APPS_FOCUS,
    COMMAND_APPS_LAUNCH,
    COMMAND_APPS_LIST,
    COMMAND_APPS_RUNNING,
    AppActionData,
    AppActionStatus,
    AppCloseArguments,
    AppListArguments,
    AppListData,
    AppNameArguments,
    AppRunningData,
    NoArguments,
    RunningApp,
)

# 호스트 에이전트에 주는 시간(초). 설치 목록을 처음 모을 때는 조금 걸립니다.
_SECONDS = 20.0
_DEFAULT_LIST_LIMIT = 50
_MAX_LIST_LIMIT = 200
_KIND_RUNNING = "running"
_KIND_INSTALLED = "installed"

REASON_FORCE = "프로그램을 강제로 끝냅니다. 저장하지 않은 작업을 잃을 수 있습니다."
_NAME_HELP = (
    "프로그램의 이름. 사용자가 말한 그대로 적습니다(예: 크롬, 한글, 메모장). 정확한 이름을 맞히려고 "
    "바꾸지 않습니다."
)
_HOST_FAILED = "{action} 못했습니다. {detail}"
_AMBIGUOUS = (
    '"{name}"에 맞는 프로그램이 여럿입니다: {candidates}. 하지 않았습니다. '
    "어느 것인지 사용자에게 물은 뒤 그 이름으로 다시 부르세요."
)
_NOT_INSTALLED = (
    '설치된 프로그램에서 "{name}"을 찾지 못했습니다. list_programs로 설치된 이름을 확인하세요.'
)
_NOT_RUNNING = (
    '실행 중인 프로그램에서 "{name}"을 찾지 못했습니다. 창이 떠 있는 프로그램만 찾습니다.'
)
_STILL_OPEN = (
    "{name}에 닫으라고 알렸지만 창 {count}개가 남아 있습니다. 저장할지 묻는 중일 수 있습니다. "
    "강제로 끝내지 않았습니다. 사용자에게 알리고 어떻게 할지 물으세요."
)


def _name_parameter() -> dict[str, Any]:
    return {
        "type": "string",
        "description": _NAME_HELP,
        "minLength": 1,
        "maxLength": APP_NAME_MAX_CHARACTERS,
    }


def _spec(
    name: str,
    title: str,
    description: str,
    properties: dict[str, Any],
    required: list[str],
    grade: PermissionGrade,
    *,
    unattended: bool = False,
) -> ToolSpec:
    """프로그램 도구의 등록 항목을 만듭니다."""
    return ToolSpec(
        name=name,
        title=title,
        description=description,
        parameters={
            "type": "object",
            "properties": properties,
            "required": required,
            "additionalProperties": False,
        },
        base_grade=grade,
        location=ExecutionLocation.HOST_AGENT,
        unattended_allowed=unattended,
    )


class _AppTool(Tool):
    """프로그램 도구의 공통 부분. 호스트 에이전트에 명령을 보내고 결과를 글로 옮깁니다."""

    def __init__(self, *, host: HostControlService, spec: ToolSpec) -> None:
        """
        @param host: 호스트 에이전트에 명령을 보내는 서비스
        @param spec: 도구의 등록 항목
        """
        self._host = host
        self._spec = spec

    @property
    def spec(self) -> ToolSpec:
        """도구의 등록 항목."""
        return self._spec

    async def summarize(self, arguments: dict[str, Any]) -> ActionSummary:
        """어느 프로그램에 하는 일인지 적습니다."""
        return ActionSummary(title=self._spec.title, target=arguments.get("name"))

    async def _ask[ResultT: BaseModel](
        self, command: str, arguments: BaseModel, result_model: type[ResultT], *, action: str
    ) -> ResultT:
        """
        호스트 에이전트에 명령을 시키고 결과를 받습니다.

        @param action: 실패했을 때 앞에 붙일 말(예: "프로그램을 실행하지")
        @raises ToolError: 호스트 에이전트에 닿지 못했거나 하지 못했다고 답했을 때
        """
        try:
            return await self._host.run(command, arguments, result_model, timeout_seconds=_SECONDS)
        except HostControlError as error:
            raise ToolError(_HOST_FAILED.format(action=action, detail=error.detail)) from error


def _unsettled(name: str, result: AppActionData, *, not_found: str) -> ToolOutput | None:
    """하지 못한 결과(여럿이 맞음, 없음)를 모델이 읽을 글로 옮깁니다. 했으면 None."""
    if result.status is AppActionStatus.AMBIGUOUS:
        candidates = ", ".join(result.candidates)
        text = _AMBIGUOUS.format(name=name, candidates=candidates)
        return ToolOutput(text=text, is_error=True, summary="맞는 프로그램이 여럿")
    if result.status is AppActionStatus.NOT_FOUND:
        return ToolOutput(text=not_found.format(name=name), is_error=True, summary="찾지 못함")
    return None


def _running_line(index: int, app: RunningApp) -> str:
    """실행 중인 프로그램 하나를 한 줄로 적습니다."""
    front = " (지금 쓰는 창)" if app.is_foreground else ""
    count = f", 창 {app.window_count}개" if app.window_count > 1 else ""
    return f'{index}. {app.name}: "{app.title}"{count}{front}'


class ListProgramsTool(_AppTool):
    """실행 중이거나 설치된 프로그램을 알려 주는 도구."""

    def __init__(self, *, host: HostControlService) -> None:
        description = (
            "이 PC에서 창이 떠 있는 실행 중인 프로그램이나, 설치된 프로그램의 이름을 알려 줍니다. "
            "무엇이 켜져 있는지, 어떤 프로그램이 설치돼 있는지 물을 때 씁니다."
        )
        properties = {
            "kind": {
                "type": "string",
                "enum": [_KIND_RUNNING, _KIND_INSTALLED],
                "description": "running은 실행 중인 프로그램, installed는 설치된 프로그램. 비우면 running입니다.",
            },
            "query": {
                "type": "string",
                "description": "설치된 프로그램을 볼 때, 이름에 들어 있는 말. 비우면 모두입니다.",
                "maxLength": APP_NAME_MAX_CHARACTERS,
            },
            "limit": {
                "type": "integer",
                "description": f"설치된 프로그램을 몇 개까지 볼지. 비우면 {_DEFAULT_LIST_LIMIT}개입니다.",
                "minimum": 1,
                "maximum": _MAX_LIST_LIMIT,
            },
        }
        spec = _spec(
            "list_programs",
            "프로그램 목록",
            description,
            properties,
            [],
            PermissionGrade.READ,
            unattended=True,
        )
        super().__init__(host=host, spec=spec)

    async def summarize(self, arguments: dict[str, Any]) -> ActionSummary:
        """무엇의 목록인지 적습니다."""
        is_installed = arguments.get("kind") == _KIND_INSTALLED
        return ActionSummary(title=self._spec.title, target="설치됨" if is_installed else "실행 중")

    async def _installed(self, arguments: dict[str, Any]) -> ToolOutput:
        request = AppListArguments(
            query=arguments.get("query") or None,
            limit=int(arguments.get("limit") or _DEFAULT_LIST_LIMIT),
        )
        listed = await self._ask(
            COMMAND_APPS_LIST, request, AppListData, action="설치된 프로그램을 알아보지"
        )
        if not listed.names:
            return ToolOutput(text="맞는 설치된 프로그램이 없습니다.", summary="0개")
        lines = "\n".join(f"- {name}" for name in listed.names)
        more = ""
        if listed.total > len(listed.names):
            more = f"\n모두 {listed.total}개 가운데 {len(listed.names)}개만 보였습니다."
        return ToolOutput(text=f"[설치된 프로그램]\n{lines}{more}", summary=f"{listed.total}개")

    async def run(self, arguments: dict[str, Any], context: ToolContext) -> ToolOutput:
        """호스트 에이전트에 목록을 물어 글로 돌려줍니다."""
        if arguments.get("kind") == _KIND_INSTALLED:
            return await self._installed(arguments)
        running = await self._ask(
            COMMAND_APPS_RUNNING,
            NoArguments(),
            AppRunningData,
            action="실행 중인 프로그램을 알아보지",
        )
        if not running.apps:
            return ToolOutput(text="창이 떠 있는 프로그램이 없습니다.", summary="0개")
        lines = [_running_line(index, app) for index, app in enumerate(running.apps, start=1)]
        text = "[실행 중인 프로그램] (앞에 있는 것부터)\n" + "\n".join(lines)
        return ToolOutput(text=text, summary=f"{len(running.apps)}개")


class OpenProgramTool(_AppTool):
    """설치된 프로그램을 이름으로 실행하는 도구."""

    def __init__(self, *, host: HostControlService) -> None:
        description = (
            "설치된 프로그램을 이름으로 실행합니다. 파일을 여는 데는 open_path를, 웹 사이트를 여는 데는 "
            "browser_open을 씁니다."
        )
        spec = _spec(
            "open_program",
            "프로그램 실행",
            description,
            {"name": _name_parameter()},
            ["name"],
            PermissionGrade.LIGHT,
        )
        super().__init__(host=host, spec=spec)

    async def run(self, arguments: dict[str, Any], context: ToolContext) -> ToolOutput:
        """호스트 에이전트에 실행하게 합니다."""
        name = str(arguments["name"])
        result = await self._ask(
            COMMAND_APPS_LAUNCH,
            AppNameArguments(name=name),
            AppActionData,
            action="프로그램을 실행하지",
        )
        unsettled = _unsettled(name, result, not_found=_NOT_INSTALLED)
        if unsettled is not None:
            return unsettled
        return ToolOutput(text=f"실행했습니다: {result.name}", summary=result.name)


class SwitchToProgramTool(_AppTool):
    """실행 중인 프로그램의 창을 맨 앞으로 가져오는 도구."""

    def __init__(self, *, host: HostControlService) -> None:
        description = (
            "실행 중인 프로그램의 창을 맨 앞으로 가져옵니다. 프로그램의 이름이나 창의 제목에 든 말로 찾습니다. "
            "실행 중이 아니면 open_program으로 실행합니다."
        )
        spec = _spec(
            "switch_to_program",
            "프로그램 전환",
            description,
            {"name": _name_parameter()},
            ["name"],
            PermissionGrade.LIGHT,
        )
        super().__init__(host=host, spec=spec)

    async def run(self, arguments: dict[str, Any], context: ToolContext) -> ToolOutput:
        """호스트 에이전트에 창을 앞으로 가져오게 합니다."""
        name = str(arguments["name"])
        result = await self._ask(
            COMMAND_APPS_FOCUS,
            AppNameArguments(name=name),
            AppActionData,
            action="프로그램으로 전환하지",
        )
        unsettled = _unsettled(name, result, not_found=_NOT_RUNNING)
        if unsettled is not None:
            return unsettled
        return ToolOutput(text=f"맨 앞으로 가져왔습니다: {result.name}", summary=result.name)


class CloseProgramTool(_AppTool):
    """실행 중인 프로그램을 닫는 도구."""

    def __init__(self, *, host: HostControlService) -> None:
        description = (
            "실행 중인 프로그램을 닫습니다. 기본은 창에 닫으라고 알리는 것이라, 저장하지 않은 것이 있으면 "
            "프로그램이 물어봅니다. force는 사용자가 강제로 끝내라고 분명히 말했을 때만 true로 두고, "
            "그때는 사용자의 승인을 받은 뒤 끝냅니다."
        )
        properties = {
            "name": _name_parameter(),
            "force": {
                "type": "boolean",
                "description": "저장을 묻지 않고 강제로 끝낼지. 비우면 보통의 닫기입니다.",
            },
        }
        spec = _spec(
            "close_program",
            "프로그램 종료",
            description,
            properties,
            ["name"],
            PermissionGrade.LIGHT,
        )
        super().__init__(host=host, spec=spec)

    def raise_grade(self, arguments: dict[str, Any]) -> GradeRaise | None:
        """강제 종료면 승인을 받게 올립니다."""
        if arguments.get("force"):
            return GradeRaise(grade=PermissionGrade.REVERSIBLE, reason=REASON_FORCE)
        return None

    async def summarize(self, arguments: dict[str, Any]) -> ActionSummary:
        """어느 프로그램을 닫는지, 강제 종료면 잃을 수 있는 것을 적습니다."""
        is_forced = bool(arguments.get("force"))
        return ActionSummary(
            title="프로그램 강제 종료" if is_forced else self._spec.title,
            target=str(arguments["name"]),
            impact="저장하지 않은 작업을 잃을 수 있습니다." if is_forced else None,
        )

    async def run(self, arguments: dict[str, Any], context: ToolContext) -> ToolOutput:
        """호스트 에이전트에 닫게 합니다."""
        name = str(arguments["name"])
        is_forced = bool(arguments.get("force"))
        result = await self._ask(
            COMMAND_APPS_CLOSE,
            AppCloseArguments(name=name, force=is_forced),
            AppActionData,
            action="프로그램을 닫지",
        )
        unsettled = _unsettled(name, result, not_found=_NOT_RUNNING)
        if unsettled is not None:
            return unsettled
        if result.status is AppActionStatus.STILL_OPEN:
            text = _STILL_OPEN.format(name=result.name, count=result.window_count)
            return ToolOutput(text=text, is_error=True, summary="창이 남아 있음")
        how = "강제로 끝냈습니다" if is_forced else "닫았습니다"
        return ToolOutput(
            text=f"{how}: {result.name} (창 {result.window_count}개)", summary=result.name
        )
