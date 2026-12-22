"""
@file app_tools.py
@description 내장 도구(SVC-BLT-02) — 프로그램을 이름으로 실행·전환·종료하고(PC-01), 창을 배치하고(PC-07), 미디어를 다루는(PC-08) 도구입니다.
@module backend.app.tools.app_tools

이름은 사용자가 말한 그대로 호스트 에이전트에 넘깁니다. 호스트 에이전트가 설치 목록과 별칭에서 찾고,
맞는 것이 여럿이면 고르지 않고 후보를 돌려줍니다. 그러면 어느 것인지 사용자에게 묻습니다.
"""

import re
from typing import Any

from pydantic import BaseModel

from backend.app.services.host_control_service import HostControlError, HostControlService
from backend.app.tools.base import (
    ActionSummary,
    GradeRaise,
    OperatedWindow,
    Tool,
    ToolContext,
    ToolError,
    ToolOutput,
    ToolSpec,
)
from backend.app.tools.friday_names import asks_about_friday_screen, mentions_friday
from shared.domain.tools import ExecutionLocation, PermissionGrade, ToolGroup
from shared.protocol.host_control import (
    APP_NAME_MAX_CHARACTERS,
    COMMAND_APPS_CLOSE,
    COMMAND_APPS_FOCUS,
    COMMAND_APPS_LAUNCH,
    COMMAND_APPS_LIST,
    COMMAND_APPS_RUNNING,
    COMMAND_MEDIA_CONTROL,
    COMMAND_WINDOWS_ARRANGE,
    MONITOR_NUMBER_MAX,
    AppActionData,
    AppActionStatus,
    AppCloseArguments,
    AppListArguments,
    AppListData,
    AppNameArguments,
    AppRunningData,
    MediaAction,
    MediaControlArguments,
    MediaControlData,
    NoArguments,
    RunningApp,
    WindowArrangeArguments,
    WindowPlacement,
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
    '설치된 프로그램에서 "{name}"을 찾지 못했습니다. 줄임말이나 별명이면 정식 이름으로(영어로 설치된 '
    "프로그램은 영어 이름으로) open_program을 한 번 더 부르세요. 그래도 없으면 사용자에게 "
    '"{name}"을 찾지 못해 열지 못했다고 먼저 말한 뒤, 설치된 프로그램의 목록을 볼지 물으세요.'
)
# "메모장 하나 더 열어 줘", "새 창으로 열어 줘"처럼 이미 떠 있어도 새로 열라는 말.
_ONE_MORE_WINDOW = re.compile(r"하나\s*더|한\s*개\s*더|새\s*창|새로\s*(?:열|띄|켜|실행)|또\s*하나")
_NOT_RUNNING = (
    '실행 중인 프로그램에서 "{name}"을 찾지 못했습니다. 창이 떠 있는 프로그램만 찾습니다.'
)
_NO_FRONT_WINDOW = (
    "지금 쓰는 창을 찾지 못했습니다. 어느 프로그램의 창인지 이름을 주어 다시 부르세요."
)
_FRONT_WINDOW = "지금 쓰는 창"
_NOT_FRIDAY_WINDOW = (
    "창을 옮기지 않았습니다. 프라이데이 자신의 화면은 창 배치로 다루지 않습니다. 프라이데이 화면을 열거나 "
    "최대화하려면 set_screen_mode에 maximized를, 최소화하려면 minimized를 넣어 부르세요. "
    "다른 모니터로 옮기려면 move_friday_screen을 부르세요."
)
_NO_WINDOW_TITLED = (
    '제목에 "{window}"이 든 창을 찾지 못했습니다. list_programs로 떠 있는 창의 제목을 확인하세요.'
)
_WHICH_WINDOW = (
    '"{window}"에 꼭 맞는 창을 고르지 못했습니다. 후보 창: {candidates}. 하지 않았습니다. '
    "어느 창인지 사용자에게 물은 뒤 window에 그 창의 제목에 든 말을 적어 다시 부르세요."
)
_OTHER_WINDOWS = (
    "이 프로그램에는 다른 창도 있습니다: {titles}. 사용자가 다른 창을 말했으면 window에 그 창의 "
    "제목에 든 말을 적어 다시 부르세요."
)
_ALL_WINDOWS = "모든 창"
# 창을 어떻게 두었는지 알리는 말.
_PLACED = {
    WindowPlacement.MINIMIZE: "최소화했습니다",
    WindowPlacement.MAXIMIZE: "최대화했습니다",
    WindowPlacement.RESTORE: "원래 크기로 되돌렸습니다",
    WindowPlacement.LEFT: "화면의 왼쪽 절반에 놓았습니다",
    WindowPlacement.RIGHT: "화면의 오른쪽 절반에 놓았습니다",
    WindowPlacement.TOP_LEFT: "화면의 왼쪽 위에 놓았습니다",
    WindowPlacement.TOP_RIGHT: "화면의 오른쪽 위에 놓았습니다",
    WindowPlacement.BOTTOM_LEFT: "화면의 왼쪽 아래에 놓았습니다",
    WindowPlacement.BOTTOM_RIGHT: "화면의 오른쪽 아래에 놓았습니다",
    WindowPlacement.TOP: "화면의 위쪽 절반에 놓았습니다",
    WindowPlacement.BOTTOM: "화면의 아래쪽 절반에 놓았습니다",
    WindowPlacement.CENTER: "화면의 가운데로 옮겼습니다",
    WindowPlacement.NEXT_MONITOR: "다음 모니터로 옮겼습니다",
    WindowPlacement.PREVIOUS_MONITOR: "이전 모니터로 옮겼습니다",
    WindowPlacement.MONITOR: "모니터를 옮겼습니다",
}
# 승인 판과 활동 기록의 대상 칸에 덧붙이는 짧은 말.
_PLACEMENT_LABELS = {
    WindowPlacement.MINIMIZE: "최소화",
    WindowPlacement.MAXIMIZE: "최대화",
    WindowPlacement.RESTORE: "원래 크기",
    WindowPlacement.LEFT: "왼쪽 절반",
    WindowPlacement.RIGHT: "오른쪽 절반",
    WindowPlacement.TOP_LEFT: "왼쪽 위",
    WindowPlacement.TOP_RIGHT: "오른쪽 위",
    WindowPlacement.BOTTOM_LEFT: "왼쪽 아래",
    WindowPlacement.BOTTOM_RIGHT: "오른쪽 아래",
    WindowPlacement.TOP: "위쪽 절반",
    WindowPlacement.BOTTOM: "아래쪽 절반",
    WindowPlacement.CENTER: "가운데",
    WindowPlacement.NEXT_MONITOR: "다음 모니터",
    WindowPlacement.PREVIOUS_MONITOR: "이전 모니터",
    WindowPlacement.MONITOR: "모니터 {monitor}번",
    WindowPlacement.MINIMIZE_ALL: "모두 내리기",
}
# 지금 모니터에서 다음이나 이전으로 옮기는 배치. 모니터의 번호를 쓰지 않습니다.
_STEPS_TO_MONITOR = (WindowPlacement.NEXT_MONITOR, WindowPlacement.PREVIOUS_MONITOR)
# monitor 칸에 모델이 적곤 하는 말. 번호로 읽거나, 다음과 이전 모니터의 배치로 읽습니다.
_MONITOR_WORDS = {
    "primary": 1,
    "main": 1,
    "first": 1,
    "주": 1,
    "주모니터": 1,
    "첫번째": 1,
    "second": 2,
    "두번째": 2,
    "third": 3,
    "세번째": 3,
    "fourth": 4,
    "네번째": 4,
}
_MONITOR_STEP_WORDS = {
    "next": WindowPlacement.NEXT_MONITOR,
    "nextmonitor": WindowPlacement.NEXT_MONITOR,
    "다음": WindowPlacement.NEXT_MONITOR,
    "다음모니터": WindowPlacement.NEXT_MONITOR,
    "previous": WindowPlacement.PREVIOUS_MONITOR,
    "previousmonitor": WindowPlacement.PREVIOUS_MONITOR,
    "prev": WindowPlacement.PREVIOUS_MONITOR,
    "이전": WindowPlacement.PREVIOUS_MONITOR,
    "이전모니터": WindowPlacement.PREVIOUS_MONITOR,
}
_MONITOR_NUMBER = re.compile(r"(?:monitor|모니터)?(\d+)(?:번|번째)?(?:monitor|모니터)?")


def _monitor_number(word: str) -> int | None:
    """띄어쓰기를 뺀 말을 모니터 번호로 읽습니다. 읽을 수 없으면 None."""
    if word in _MONITOR_WORDS:
        return _MONITOR_WORDS[word]
    matched = _MONITOR_NUMBER.fullmatch(word)
    return int(matched.group(1)) if matched else None


_MEDIA_LABELS = {
    MediaAction.PLAY_PAUSE: "재생/일시정지",
    MediaAction.NEXT: "다음",
    MediaAction.PREVIOUS: "이전",
    MediaAction.STOP: "정지",
}
# 웹 페이지를 열거나 다루는 도구. 같은 턴에 이 도구로 영상 페이지를 열었으면 영상은 저절로 재생됩니다.
_WEB_PAGE_TOOLS = frozenset({"browser_open", "browser_click", "browser_type"})
# 재생 중인 것을 멈추게 하는 동작.
_STOPPING_ACTIONS = frozenset({MediaAction.PLAY_PAUSE, MediaAction.STOP})
_PAGE_PLAYS_BY_ITSELF = (
    "누르지 않았습니다. 이번 턴에 웹 페이지를 열었습니다. 웹 페이지의 영상은 영상 페이지가 열리면 저절로 "
    "재생되므로, 이 키를 누르면 재생 중인 영상이 오히려 멈춥니다. 영상 페이지를 열었으면 이미 재생한 "
    "것입니다. 더 할 일은 없으니, 다시 시도하겠다고 하지 말고 무엇을 틀었는지(영상 제목)만 알리세요."
)
_MEDIA_PRESSED = (
    "{label} 키를 눌렀습니다. 재생 중인 것이 있었는지, 실제로 바뀌었는지는 알 수 없습니다."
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
        group=ToolGroup.APPS,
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


def _operated(result: AppActionData) -> OperatedWindow | None:
    """다룬 창의 이름과 자리를 화면에 알릴 모양으로 옮깁니다. 자리를 모르면 None."""
    # 사람이 알아보기 쉬운 창의 제목을 먼저 쓰고, 없으면 프로그램의 이름을 씁니다.
    name = result.window_title or result.name
    if name is None or result.rect is None:
        return None
    return OperatedWindow(name=name, rect=result.rect)


def _unsettled(name: str, result: AppActionData, *, not_found: str) -> ToolOutput | None:
    """하지 못한 결과(여럿이 맞음, 없음)를 모델이 읽을 글로 옮깁니다. 했으면 None."""
    if result.status is AppActionStatus.AMBIGUOUS:
        candidates = ", ".join(result.candidates)
        text = _AMBIGUOUS.format(name=name, candidates=candidates)
        return ToolOutput(text=text, is_error=True, summary="맞는 프로그램이 여럿")
    if result.status is AppActionStatus.NOT_FOUND:
        return ToolOutput(text=not_found.format(name=name), is_error=True, summary="찾지 못함")
    return None


# 실행 중인 프로그램 목록의 첫 줄. 작은 모델이 실행 파일의 이름까지 모두 읽어 답이 길어지는 일을 막습니다.
_SAY_WINDOWS_BRIEFLY = (
    "[답하는 법] 사용자에게는 따옴표 안의 창 제목이나 프로그램의 흔한 이름으로 말하고, .exe로 끝나는 실행 파일 "
    "이름과 경로는 읽지 마세요. 다섯 개가 넘으면 앞의 다섯 개만 말하고 나머지는 '그 밖에 몇 개'라고 하세요."
)


def _running_line(index: int, app: RunningApp) -> str:
    """실행 중인 프로그램 하나를 적습니다. 창이 여럿이면 창마다의 제목을 아래에 붙입니다."""
    front = " (지금 쓰는 창)" if app.is_foreground else ""
    count = f", 창 {app.window_count}개" if app.window_count > 1 else ""
    line = f'{index}. {app.name}: "{app.title}"{count}{front}'
    windows = "".join(f'\n   - 창: "{title}"' for title in app.window_titles)
    return line + windows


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
        text = f"{_SAY_WINDOWS_BRIEFLY}\n[실행 중인 프로그램] (앞에 있는 것부터)\n" + "\n".join(
            lines
        )
        return ToolOutput(text=text, summary=f"{len(running.apps)}개")


class OpenProgramTool(_AppTool):
    """설치된 프로그램을 이름으로 실행하는 도구."""

    def __init__(self, *, host: HostControlService) -> None:
        description = (
            "설치된 프로그램을 이름으로 실행합니다. 이미 떠 있으면 새로 열지 않고 그 창을 맨 앞으로 가져옵니다. "
            "파일을 여는 데는 open_path를, 웹 사이트를 여는 데는 browser_open을 씁니다."
        )
        new_window = {
            "type": "boolean",
            "description": "이미 떠 있어도 창을 하나 더 열려면 true. '하나 더', '새 창'이라고 했을 때만 씁니다.",
        }
        spec = _spec(
            "open_program",
            "프로그램 실행",
            description,
            {"name": _name_parameter(), "new_window": new_window},
            ["name"],
            PermissionGrade.LIGHT,
        )
        super().__init__(host=host, spec=spec)

    def fit_to_request(self, arguments: dict[str, Any], request_text: str) -> dict[str, Any]:
        """사용자가 "하나 더", "새 창"이라고 했으면 이미 떠 있어도 새로 열게 표시합니다."""
        if arguments.get("new_window") is True:
            return arguments
        if _ONE_MORE_WINDOW.search(request_text) is None:
            return arguments
        return {**arguments, "new_window": True}

    async def run(self, arguments: dict[str, Any], context: ToolContext) -> ToolOutput:
        """호스트 에이전트에 실행하게 합니다."""
        name = str(arguments["name"])
        wants_new = arguments.get("new_window") is True
        result = await self._ask(
            COMMAND_APPS_LAUNCH,
            AppNameArguments(name=name, reuses_running=not wants_new),
            AppActionData,
            action="프로그램을 실행하지",
        )
        unsettled = _unsettled(name, result, not_found=_NOT_INSTALLED)
        if unsettled is not None:
            return unsettled
        # 이미 떠 있던 창을 앞으로 가져오기만 했으면 그렇게 알립니다.
        if result.was_running:
            window = f' "{result.window_title}" 창' if result.window_title else " 창"
            # 실행 파일 이름(chrome.exe)이 아니라 사용자가 말한 이름으로 알립니다.
            text = f"{name}은(는) 이미 떠 있어 새로 열지 않고{window}을 맨 앞으로 가져왔습니다."
            return ToolOutput(text=text, summary=f"{name} · 이미 떠 있음")
        # 창이 맨 앞에 뜬 것까지 확인했으면 알립니다. 이어서 글을 적거나 화면을 다룰 창이 그 창입니다.
        if result.window_title:
            text = f'실행했습니다: {result.name}. "{result.window_title}" 창이 맨 앞에 있습니다.'
        else:
            text = f"실행했습니다: {result.name}. 창이 맨 앞에 뜬 것은 확인하지 못했습니다."
        return ToolOutput(text=text, summary=result.name)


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
        return ToolOutput(
            text=f"맨 앞으로 가져왔습니다: {result.name}",
            summary=result.name,
            operated=_operated(result),
        )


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


class ArrangeWindowTool(_AppTool):
    """창을 최소화, 최대화하거나 화면 안이나 다른 모니터로 옮기는 도구."""

    def __init__(self, *, host: HostControlService) -> None:
        description = (
            "창 하나를 최소화, 최대화, 원래 크기로 하거나, 화면의 반이나 사분의 일, 가운데로 옮기거나, "
            "다른 모니터로 옮깁니다. name을 비우면 지금 쓰는(맨 앞의) 창에 합니다. 한 프로그램의 창이 "
            "여럿이면(카카오톡의 대화방, 크롬 창 둘) window에 그 창의 제목에 든 말을 적어 고릅니다. "
            "minimize_all은 모든 창을 내려 바탕 화면을 보입니다. 창을 맨 앞으로 가져오기만 할 때는 "
            "switch_to_program을 씁니다. 프라이데이 자신의 화면('프라이데이 최소화', '프라이데이 화면 열어')은 "
            "set_screen_mode로, 프라이데이 화면을 다른 모니터로 옮기는 것은 move_friday_screen으로 다룹니다."
        )
        properties = {
            "name": _name_parameter(),
            "placement": {
                "type": "string",
                "enum": [placement.value for placement in WindowPlacement],
                "description": (
                    "창을 어떻게 둘지. left, right, top, bottom은 화면의 절반, top_left 같은 것은 "
                    "사분의 일, center는 크기 그대로 가운데, restore는 최소화하거나 최대화한 창을 원래 "
                    "크기로 되돌립니다. next_monitor와 previous_monitor는 다음과 이전 모니터, monitor는 "
                    "monitor에 적은 번호의 모니터로 옮깁니다."
                ),
            },
            "window": {
                "type": "string",
                "description": (
                    "창의 제목에 든 말. 프로그램의 이름은 name에 적고, 이 칸에는 한 프로그램의 창이 "
                    "여럿일 때 어느 창인지만 적습니다(예: 카카오톡의 대화방 이름, 문서의 이름)."
                ),
                "minLength": 1,
                "maxLength": APP_NAME_MAX_CHARACTERS,
            },
            "monitor": {
                "type": "integer",
                "minimum": 1,
                "maximum": MONITOR_NUMBER_MAX,
                "description": (
                    "옮겨 갈 모니터의 번호(숫자). 1이 주 모니터입니다. placement가 monitor면 그 모니터로 "
                    "옮기기만 하고, left나 maximize 같은 배치와 함께 적으면 그 모니터로 옮긴 뒤 그렇게 "
                    "둡니다(예: '크롬 2번 모니터 왼쪽에' → placement left, monitor 2)."
                ),
            },
        }
        spec = _spec(
            "arrange_window",
            "창 배치",
            description,
            properties,
            ["placement"],
            PermissionGrade.LIGHT,
        )
        super().__init__(host=host, spec=spec)

    def mismatch(self, arguments: dict[str, Any], request_text: str) -> str | None:
        """
        프라이데이 자신의 화면("프라이데이 최대화", "프라이데이 다른 모니터로")은 프라이데이 화면의 도구로 돌려보냅니다.

        창 이름에 프라이데이를 적었거나, 이름 없이 프라이데이를 부르자마자 화면에 할 일을 말한 경우입니다.
        이름 없이 그대로 두면 맨 앞의 다른 창이 내려가거나 커집니다.
        """
        if arguments.get("placement") == WindowPlacement.MINIMIZE_ALL.value:
            return None
        name = str(arguments.get("name") or "")
        window = str(arguments.get("window") or "")
        if mentions_friday(name) or mentions_friday(window):
            return _NOT_FRIDAY_WINDOW
        if not name and not window and asks_about_friday_screen(request_text):
            return _NOT_FRIDAY_WINDOW
        return None

    def normalize(self, arguments: dict[str, Any]) -> dict[str, Any]:
        """
        monitor 칸에 숫자 대신 적은 말을 바로잡습니다.

        "2", "2번", "second"는 2로, "next_monitor"와 "previous_monitor"는 그 배치로 옮깁니다.
        """
        raw = arguments.get("monitor")
        if raw is None or isinstance(raw, int):
            return arguments
        fixed = dict(arguments)
        word = re.sub(r"[\s_\-]+", "", str(raw).casefold())
        if word in _MONITOR_STEP_WORDS:
            fixed.pop("monitor")
            fixed["placement"] = _MONITOR_STEP_WORDS[word].value
            return fixed
        number = _monitor_number(word)
        if number is None:
            return arguments
        fixed["monitor"] = number
        return fixed

    @staticmethod
    def _label(placement: WindowPlacement, arguments: dict[str, Any]) -> str:
        """배치를 짧게 적습니다. 모니터의 번호가 있으면 번호를 넣습니다."""
        monitor = arguments.get("monitor")
        label = _PLACEMENT_LABELS[placement].format(monitor=monitor or "?")
        moves_first = placement not in (*_STEPS_TO_MONITOR, WindowPlacement.MONITOR)
        if monitor is not None and moves_first and placement is not WindowPlacement.MINIMIZE_ALL:
            label = f"모니터 {monitor}번 · {label}"
        return label

    async def summarize(self, arguments: dict[str, Any]) -> ActionSummary:
        """어느 창을 어떻게 두는지 적습니다."""
        placement = WindowPlacement(arguments["placement"])
        window = _ALL_WINDOWS
        if placement is not WindowPlacement.MINIMIZE_ALL:
            name = arguments.get("name") or None
            title = arguments.get("window") or None
            parts = [str(part) for part in (name, title) if part]
            window = " · ".join(parts) if parts else _FRONT_WINDOW
        return ActionSummary(
            title=self._spec.title, target=f"{window} · {self._label(placement, arguments)}"
        )

    async def run(self, arguments: dict[str, Any], context: ToolContext) -> ToolOutput:
        """호스트 에이전트에 창을 배치하게 합니다."""
        placement = WindowPlacement(arguments["placement"])
        name = arguments.get("name") or None
        window = arguments.get("window") or None
        monitor = arguments.get("monitor")
        if placement in _STEPS_TO_MONITOR:
            monitor = None
        if placement is WindowPlacement.MONITOR and monitor is None:
            return ToolOutput(
                text="몇 번 모니터로 옮길지 monitor에 번호를 적어 다시 부르세요(1이 주 모니터).",
                is_error=True,
                summary="모니터 번호 없음",
            )
        # 모든 창을 내릴 때는 이름과 모니터를 보내지 않습니다(모델이 적었더라도).
        if placement is WindowPlacement.MINIMIZE_ALL:
            name, window, monitor = None, None, None
        result = await self._ask(
            COMMAND_WINDOWS_ARRANGE,
            WindowArrangeArguments(name=name, placement=placement, window=window, monitor=monitor),
            AppActionData,
            action="창을 배치하지",
        )
        if placement is WindowPlacement.MINIMIZE_ALL:
            text = f"모든 창을 내렸습니다(창 {result.window_count}개)."
            return ToolOutput(text=text, summary=f"창 {result.window_count}개")
        if result.status is AppActionStatus.WHICH_WINDOW:
            candidates = ", ".join(f'"{title}"' for title in result.candidates)
            text = _WHICH_WINDOW.format(window=window, candidates=candidates)
            return ToolOutput(text=text, is_error=True, summary="맞는 창이 여럿")
        if window is not None and name is None and result.status is AppActionStatus.NOT_FOUND:
            text = _NO_WINDOW_TITLED.format(window=window)
            return ToolOutput(text=text, is_error=True, summary="찾지 못함")
        if name is None and result.status is AppActionStatus.NOT_FOUND:
            return ToolOutput(text=_NO_FRONT_WINDOW, is_error=True, summary="찾지 못함")
        unsettled = _unsettled(str(name), result, not_found=_NOT_RUNNING)
        if unsettled is not None:
            return unsettled
        return ToolOutput(
            text=self._placed_text(placement, result),
            summary=result.window_title or result.name,
            operated=_operated(result),
        )

    @staticmethod
    def _placed_text(placement: WindowPlacement, result: AppActionData) -> str:
        """어떻게 두었는지, 어느 창에 했는지, 같은 프로그램의 다른 창이 있는지 적습니다."""
        done = _PLACED[placement]
        if result.monitor is not None and placement is WindowPlacement.MONITOR:
            done = f"{result.monitor}번 모니터로 옮겼습니다"
        elif result.monitor is not None and placement not in _STEPS_TO_MONITOR:
            done = f"{result.monitor}번 모니터로 옮기고 {done}"
        elif result.monitor is not None:
            done = f"{done}({result.monitor}번 모니터)"
        target = str(result.name)
        if result.window_title and result.other_windows:
            target = f'{result.name}의 창 "{result.window_title}"'
        text = f"{done}: {target}"
        if result.other_windows:
            titles = ", ".join(f'"{title}"' for title in result.other_windows)
            text += "\n" + _OTHER_WINDOWS.format(titles=titles)
        return text


class ControlMediaTool(_AppTool):
    """재생 중인 음악이나 영상을 다루는 도구."""

    def __init__(self, *, host: HostControlService) -> None:
        description = (
            "재생 중인 음악이나 영상에 재생/일시정지, 다음, 이전, 정지를 시킵니다. 키보드의 미디어 키를 "
            "누르는 것과 같아, 어느 프로그램이 받는지는 Windows가 정합니다. 웹 페이지의 영상을 처음 틀 "
            "때는 쓰지 않습니다(유튜브는 영상 링크를 누르면 저절로 재생되고, 이 키는 재생 중인 것을 멈춥니다)."
        )
        properties = {
            "action": {
                "type": "string",
                "enum": [action.value for action in MediaAction],
                "description": "play_pause는 재생과 일시정지를 번갈아 합니다.",
            }
        }
        spec = _spec(
            "control_media",
            "미디어 제어",
            description,
            properties,
            ["action"],
            PermissionGrade.LIGHT,
        )
        super().__init__(host=host, spec=spec)

    def out_of_order(
        self, arguments: dict[str, Any], request_text: str, succeeded: frozenset[str]
    ) -> str | None:
        """
        같은 턴에 웹 페이지를 열었으면 재생/일시정지와 정지는 하지 않고 돌려보냅니다.

        "유튜브에서 ○○ 노래 틀어줘"에 영상을 누른 뒤 "재생하겠습니다"라며 이 키를 누르면, 저절로 재생되던
        영상이 멈춥니다.
        """
        if MediaAction(arguments["action"]) in _STOPPING_ACTIONS and succeeded & _WEB_PAGE_TOOLS:
            return _PAGE_PLAYS_BY_ITSELF
        return None

    async def summarize(self, arguments: dict[str, Any]) -> ActionSummary:
        """어떤 동작인지 적습니다."""
        label = _MEDIA_LABELS[MediaAction(arguments["action"])]
        return ActionSummary(title=self._spec.title, target=label)

    async def run(self, arguments: dict[str, Any], context: ToolContext) -> ToolOutput:
        """호스트 에이전트에 미디어 키를 누르게 합니다."""
        action = MediaAction(arguments["action"])
        result = await self._ask(
            COMMAND_MEDIA_CONTROL,
            MediaControlArguments(action=action),
            MediaControlData,
            action="미디어를 다루지",
        )
        label = _MEDIA_LABELS[result.action]
        return ToolOutput(text=_MEDIA_PRESSED.format(label=label), summary=label)
