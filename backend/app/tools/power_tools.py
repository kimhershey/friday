"""
@file power_tools.py
@description 내장 도구(SVC-BLT-06) — 화면 잠금, 절전, 최대 절전, 종료, 재시작을 하는 도구입니다(PW-01, PW-06).
@module backend.app.tools.power_tools

- 화면 잠금은 1등급, 그 밖의 동작은 2등급입니다(승인을 받은 뒤에 함).
- 종료와 재시작은 승인을 묻기 전에 열려 있는 프로그램을 알아보고, 그 이름을 승인 내용에 적습니다(PW-06).
- 몇 분 뒤에 끄는 지연 실행은 알람과 예약(P4)에서 다룹니다. 여기서는 바로 하는 동작만 합니다.
"""

from typing import Any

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
from shared.domain.tools import ExecutionLocation, PermissionGrade, ToolGroup
from shared.protocol.host_control import (
    COMMAND_APPS_RUNNING,
    COMMAND_POWER_RUN,
    AppRunningData,
    NoArguments,
    PowerAction,
    PowerArguments,
    PowerData,
    RunningApp,
)

# 호스트 에이전트에 주는 시간(초).
_SECONDS = 20.0
_TIMEOUT_MARGIN_SECONDS = 10.0
# 승인을 묻기 전에 열려 있는 프로그램을 알아보는 데 주는 시간(초). 승인 판이 늦게 뜨지 않게 짧게 둡니다.
_LOOK_SECONDS = 5.0
# 승인 내용에 이름을 적는 프로그램의 수와, 이름 하나의 가장 긴 길이.
_NAMED_APPS = 3
_NAME_LENGTH = 30

REASON_SUSPEND = "PC가 깨어날 때까지 프라이데이를 포함한 모든 일이 멈춥니다."
REASON_SHUTDOWN = "실행 중인 프로그램이 모두 닫힙니다."

_BAD_ACTION = "action은 lock, sleep, hibernate, shutdown, restart 가운데 하나입니다."
_HOST_FAILED = "전원 동작을 하지 못했습니다. {detail}"
_TITLES = {
    PowerAction.LOCK: "화면 잠금",
    PowerAction.SLEEP: "PC 절전",
    PowerAction.HIBERNATE: "PC 최대 절전",
    PowerAction.SHUTDOWN: "PC 종료",
    PowerAction.RESTART: "PC 재시작",
}
_ACCEPTED = {
    PowerAction.SLEEP: "PC를 절전으로 보냅니다.",
    PowerAction.HIBERNATE: "PC를 최대 절전으로 보냅니다.",
    PowerAction.SHUTDOWN: "PC를 끕니다.",
    PowerAction.RESTART: "PC를 다시 시작합니다.",
}
_LOCKED = "화면을 잠갔습니다."
_SUSPEND_IMPACT = "깨울 때까지 프라이데이도 멈춥니다. 하던 작업은 그대로 남습니다."
_NO_OPEN_APPS = "열려 있는 프로그램은 없습니다."
_OPEN_APPS = (
    "열려 있는 프로그램 {count}개({names})가 닫힙니다. 저장하지 않은 작업은 잃을 수 있습니다."
)
_APPS_UNKNOWN = (
    "열려 있는 프로그램을 확인하지 못했습니다. 저장하지 않은 작업이 없는지 확인해 주세요."
)
_AFTER_ACCEPTED = (
    " 프로그램을 강제로 닫지 않으므로, 저장할지 묻는 프로그램이 있으면 거기서 멈출 수 있습니다. "
    "이 뒤에는 다른 도구를 쓰지 말고 사용자에게 짧게 알리세요."
)
_SHUTDOWN_ACTIONS = frozenset({PowerAction.SHUTDOWN, PowerAction.RESTART})


def _action_of(arguments: dict[str, Any]) -> PowerAction | None:
    """모델이 준 인자에서 전원 동작을 읽습니다. 모르는 값이면 None."""
    try:
        return PowerAction(str(arguments.get("action", "")))
    except ValueError:
        return None


def _app_label(app: RunningApp) -> str:
    """승인 내용에 적을 프로그램의 이름. 창의 제목이 있으면 제목을 씁니다(사용자가 알아보는 이름)."""
    label = app.title.strip() or app.name
    if len(label) <= _NAME_LENGTH:
        return label
    return label[: _NAME_LENGTH - 1].rstrip() + "…"


def _open_apps_text(apps: list[RunningApp]) -> str:
    """열려 있는 프로그램을 승인 내용의 한 문장으로 옮깁니다."""
    if not apps:
        return _NO_OPEN_APPS
    names = ", ".join(_app_label(app) for app in apps[:_NAMED_APPS])
    rest = len(apps) - _NAMED_APPS
    if rest > 0:
        names += f" 외 {rest}개"
    return _OPEN_APPS.format(count=len(apps), names=names)


def _delay_text(seconds: float) -> str:
    whole = round(seconds)
    return "곧" if whole <= 0 else f"{whole}초 뒤에"


class ControlPowerTool(Tool):
    """화면 잠금, 절전, 최대 절전, 종료, 재시작을 하는 도구."""

    def __init__(self, *, host: HostControlService) -> None:
        """
        @param host: 호스트 에이전트에 명령을 보내는 서비스
        """
        self._host = host
        self._spec = ToolSpec(
            name="control_power",
            title="전원 제어",
            description=(
                "이 PC의 화면을 잠그거나(lock), 절전(sleep)·최대 절전(hibernate)으로 보내거나, "
                "끄거나(shutdown), 다시 시작(restart)합니다. 잠금 말고는 사용자의 승인을 받은 뒤에 합니다. "
                "'30분 뒤에 꺼 줘'처럼 시간을 두고 하는 일은 아직 할 수 없습니다. 그런 부탁에는 "
                "이 도구를 쓰지 말고, 지금은 바로 끄는 것만 된다고 답합니다."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "action": {
                        "type": "string",
                        "enum": [action.value for action in PowerAction],
                        "description": (
                            "lock은 화면 잠금, sleep은 절전, hibernate는 최대 절전, "
                            "shutdown은 종료, restart는 재시작."
                        ),
                    },
                },
                "required": ["action"],
                "additionalProperties": False,
            },
            base_grade=PermissionGrade.LIGHT,
            group=ToolGroup.POWER,
            location=ExecutionLocation.HOST_AGENT,
            timeout_seconds=_SECONDS + _TIMEOUT_MARGIN_SECONDS,
        )

    @property
    def spec(self) -> ToolSpec:
        """도구의 등록 항목."""
        return self._spec

    def raise_grade(self, arguments: dict[str, Any]) -> GradeRaise | None:
        """화면 잠금 말고는 승인을 받게 올립니다. 알 수 없는 동작도 올립니다(실행에서 거절)."""
        action = _action_of(arguments)
        if action is PowerAction.LOCK:
            return None
        if action in (PowerAction.SLEEP, PowerAction.HIBERNATE):
            return GradeRaise(grade=PermissionGrade.REVERSIBLE, reason=REASON_SUSPEND)
        return GradeRaise(grade=PermissionGrade.REVERSIBLE, reason=REASON_SHUTDOWN)

    async def _open_apps_impact(self) -> str:
        """열려 있는 프로그램을 알아보고 승인 내용의 문장으로 돌려줍니다(PW-06)."""
        try:
            running = await self._host.run(
                COMMAND_APPS_RUNNING, NoArguments(), AppRunningData, timeout_seconds=_LOOK_SECONDS
            )
        except HostControlError:
            # 알아보지 못했으면 없다고 하지 않고, 확인하지 못했다고 알립니다.
            return _APPS_UNKNOWN
        return _open_apps_text(running.apps)

    async def summarize(self, arguments: dict[str, Any]) -> ActionSummary:
        """무엇을 하는지와, 종료·재시작이면 열려 있는 프로그램을 적습니다."""
        action = _action_of(arguments)
        if action is None:
            return ActionSummary(title=self._spec.title, target=str(arguments.get("action", "")))
        title = _TITLES[action]
        if action in _SHUTDOWN_ACTIONS:
            return ActionSummary(title=title, impact=await self._open_apps_impact())
        if action is PowerAction.LOCK:
            return ActionSummary(title=title)
        return ActionSummary(title=title, impact=_SUSPEND_IMPACT)

    async def run(self, arguments: dict[str, Any], context: ToolContext) -> ToolOutput:
        """호스트 에이전트에 전원 동작을 시키고, 언제 하는지를 돌려줍니다."""
        action = _action_of(arguments)
        if action is None:
            raise ToolError(_BAD_ACTION)
        try:
            result = await self._host.run(
                COMMAND_POWER_RUN,
                PowerArguments(action=action),
                PowerData,
                timeout_seconds=_SECONDS,
            )
        except HostControlError as error:
            raise ToolError(_HOST_FAILED.format(detail=error.detail)) from error

        if result.action is PowerAction.LOCK:
            return ToolOutput(text=_LOCKED, summary=_TITLES[action])
        when = _delay_text(result.delay_seconds)
        text = f"{when} {_ACCEPTED[result.action]}{_AFTER_ACCEPTED}"
        return ToolOutput(text=text, summary=f"{_TITLES[action]} · {when}")
