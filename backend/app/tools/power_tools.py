"""
@file power_tools.py
@description 내장 도구(SVC-BLT-06) — 화면 잠금, 절전, 최대 절전, 종료, 재시작을 하는 도구입니다(PW-01, PW-06).
@module backend.app.tools.power_tools

- 화면 잠금은 1등급, 그 밖의 동작은 2등급입니다(승인을 받은 뒤에 함).
- 종료와 재시작은 승인을 묻기 전에 열려 있는 프로그램과 프라이데이가 하던 작업을 알아보고, 승인 내용에 적습니다(PW-06).
- PC를 깨워야 하는 예약이 남아 있으면 종료를 최대 절전으로 바꿔서 하고, 그 까닭을 승인 내용과 결과에 적습니다(PW-02).
- 때(`when`)를 적으면 바로 하지 않고 전원 예약으로 맞춰 둡니다("30분 뒤에 꺼 줘"). 승인은 맞출 때 받고,
  그 시각에는 다시 묻지 않습니다. 그 전에는 예약 지우기로 취소합니다.
"""

import logging
import re
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any, Protocol

from sqlalchemy.exc import SQLAlchemyError

from backend.app.core.errors import ApiError
from backend.app.services.host_control_service import HostControlError, HostControlService
from backend.app.services.job_phrases import job_title
from backend.app.services.power_off_service import PowerOffService
from backend.app.services.schedule_service import ScheduleService
from backend.app.tools.base import (
    ActionSummary,
    GradeRaise,
    Tool,
    ToolContext,
    ToolError,
    ToolOutput,
    ToolSpec,
)
from backend.app.tools.friday_names import mentions_friday
from shared.domain.jobs import JobKind
from shared.domain.schedule_phrases import parse_time_phrase, say_schedule_time
from shared.domain.schedules import ScheduleTime
from shared.domain.tools import ExecutionLocation, PermissionGrade, ToolGroup
from shared.protocol.host_control import (
    COMMAND_APPS_RUNNING,
    AppRunningData,
    NoArguments,
    PowerAction,
    RunningApp,
)

logger = logging.getLogger(__name__)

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
# 사용자가 PC를 가리켰다고 볼 낱말. 호출어 "프라이데이"만 있고 이것이 없으면 프라이데이 자신을 끄라는 말로 봅니다.
_NAMES_THE_PC = re.compile(r"pc|피씨|컴퓨터|노트북|본체|전원|윈도우", re.IGNORECASE)
_NOT_THE_PC = (
    "PC를 다루지 않았습니다. 사용자는 PC가 아니라 프라이데이를 {what} 했습니다. "
    "프라이데이를 끄라는 말이면 quit_friday를 쓰고, 다시 시작하라는 말이면 프라이데이를 다시 시작하는 "
    "기능은 없다고(끈 뒤에 다시 켜야 한다고) 답하세요. PC를 끄려는 것인지 분명하지 않으면 사용자에게 물어보세요."
)
_WHAT_USER_ASKED = {PowerAction.SHUTDOWN: "끄라고", PowerAction.RESTART: "다시 시작하라고"}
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
    "열려 있는 프로그램을 확인하지 못했습니다. 저장하지 않은 작업이 없는지 확인해 주십시오."
)
_RUNNING_JOBS = " 프라이데이가 하던 작업 {count}개({names})도 도중에 멈춥니다."
_AFTER_ACCEPTED = (
    " 프로그램을 강제로 닫지 않으므로, 저장할지 묻는 프로그램이 있으면 거기서 멈출 수 있습니다. "
    "이 뒤에는 다른 도구를 쓰지 말고 사용자에게 짧게 알리세요."
)
_SHUTDOWN_ACTIONS = frozenset({PowerAction.SHUTDOWN, PowerAction.RESTART})
_TELL_WHY = " {note} 사용자에게 이 까닭도 함께 알리세요."

_BAD_WHEN = (
    "'{phrase}'에서 앞으로 올 때를 읽지 못했습니다. "
    "when에는 '30분 뒤', '밤 11시', '내일 오전 1시'처럼 사용자가 한 말을 그대로 적습니다."
)
_SCHEDULE_TITLE = "{title} 예약"
_SCHEDULE_IMPACT = (
    "그 시각에 다시 묻지 않고 수행합니다. 그 전에는 말이나 예약 창에서 취소할 수 있습니다."
)
_SCHEDULE_CLOSES_APPS = " 그때 열려 있는 프로그램은 닫히고, 저장하지 않은 작업은 잃을 수 있습니다."
_SCHEDULED = (
    "{when}에 하도록 {title}을(를) 예약했습니다. 번호: {schedule_id}. "
    "사용자가 취소를 바라면 delete_schedule에 이 번호를 넘깁니다. "
    "이 뒤에는 다른 도구를 쓰지 말고 사용자에게 언제 하는지와 취소할 수 있음을 짧게 알리세요."
)
_SCHEDULE_FAILED = "전원 예약을 만들지 못했습니다. {detail}"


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


class UnfinishedJobs(Protocol):
    """끝나지 않은 작업의 종류를 내주는 약속."""

    async def kinds(self) -> list[JobKind]: ...


def _running_jobs_text(kinds: list[JobKind]) -> str:
    """프라이데이가 하던 작업을 승인 내용의 한 문장으로 옮깁니다. 없으면 빈 글."""
    if not kinds:
        return ""
    names = ", ".join(job_title(kind) for kind in kinds[:_NAMED_APPS])
    rest = len(kinds) - _NAMED_APPS
    if rest > 0:
        names += f" 외 {rest}개"
    return _RUNNING_JOBS.format(count=len(kinds), names=names)


class ControlPowerTool(Tool):
    """화면 잠금, 절전, 최대 절전, 종료, 재시작을 하는 도구. 때를 적으면 그 시각으로 예약합니다."""

    def __init__(
        self,
        *,
        host: HostControlService,
        schedules: ScheduleService,
        jobs: UnfinishedJobs | None = None,
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        """
        @param host: 호스트 에이전트에 명령을 보내는 서비스
        @param schedules: 예약 서비스. 미뤄 둔 전원 동작을 전원 예약으로 맞춥니다.
        @param jobs: 끝나지 않은 작업을 읽는 서비스. 없으면 작업은 알리지 않습니다.
        @param now: 지금 시각(UTC)을 주는 함수. 승인 내용에 적을 때를 읽을 때 씁니다.
        """
        self._host = host
        self._schedules = schedules
        self._jobs = jobs
        self._power_off = PowerOffService(host=host, schedules=schedules)
        self._now = now
        self._spec = ToolSpec(
            name="control_power",
            title="전원 제어",
            description=(
                "이 PC의 화면을 잠그거나(lock), 절전(sleep)·최대 절전(hibernate)으로 보내거나, "
                "끄거나(shutdown), 다시 시작(restart)합니다. 잠금 말고는 사용자의 승인을 받은 뒤에 합니다. "
                "'30분 뒤에 꺼 줘'처럼 시간을 두고 하는 일은 when에 그 때를 적습니다. 그러면 바로 하지 않고 "
                "예약해 두며, 그 전에 취소하려면 list_schedules로 번호를 찾아 delete_schedule을 씁니다. "
                "PC를 깨워야 하는 알람이나 예약이 남아 있으면 종료 대신 최대 절전으로 내리고, "
                "결과에 그 까닭을 적습니다. "
                "PC 전체를 다루는 도구입니다. '프라이데이 종료', '프라이데이 꺼 줘'처럼 프라이데이 자신을 "
                "끄라는 말에는 쓰지 않고 quit_friday를 씁니다. '프라이데이 재시작'에도 쓰지 않습니다"
                "(PC가 다시 시작됩니다). 사용자가 PC나 컴퓨터를 끄라고 할 때만 씁니다."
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
                    "when": {
                        "type": "string",
                        "description": (
                            "나중에 할 때만 적습니다. '30분 뒤', '밤 11시'처럼 사용자가 한 말 그대로. "
                            "지금 바로 할 때는 적지 않습니다."
                        ),
                        "maxLength": 100,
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

    async def _running_jobs_impact(self) -> str:
        """프라이데이가 하던 작업을 알아보고 승인 내용에 붙일 문장으로 돌려줍니다(PW-06)."""
        if self._jobs is None:
            return ""
        try:
            kinds = await self._jobs.kinds()
        except (SQLAlchemyError, OSError) as error:
            # 작업을 읽지 못해도 전원 동작의 승인은 그대로 묻습니다.
            logger.warning("끝나지 않은 작업을 읽지 못했습니다: %s", type(error).__name__)
            return ""
        return _running_jobs_text(kinds)

    def _when_of(self, arguments: dict[str, Any], now: datetime) -> ScheduleTime | None:
        """
        인자에서 나중에 할 때를 읽습니다.

        @returns: 읽은 때. 지금 바로 하는 것이면 None
        @raises ToolError: 때를 적었는데 읽지 못했거나 이미 지난 때일 때
        """
        phrase = str(arguments.get("when") or "").strip()
        if not phrase:
            return None
        spec = parse_time_phrase(phrase, now.astimezone(self._schedules.zone))
        if spec is None:
            raise ToolError(_BAD_WHEN.format(phrase=phrase))
        return spec

    async def summarize(self, arguments: dict[str, Any]) -> ActionSummary:
        """무엇을 하는지와, 종료·재시작이면 열려 있는 프로그램과 하던 작업을 적습니다. 예약이면 그 때를 적습니다."""
        action = _action_of(arguments)
        if action is None:
            return ActionSummary(title=self._spec.title, target=str(arguments.get("action", "")))
        title = _TITLES[action]

        # 나중에 하는 것: 언제 하는지와, 그 시각에는 다시 묻지 않음을 알립니다.
        when = self._when_of(arguments, self._now())
        if when is not None:
            impact = _SCHEDULE_IMPACT
            if action in _SHUTDOWN_ACTIONS:
                impact += _SCHEDULE_CLOSES_APPS
            return ActionSummary(
                title=_SCHEDULE_TITLE.format(title=title),
                target=say_schedule_time(when),
                impact=impact,
            )

        # 종료인데 PC를 깨워야 하는 예약이 있으면, 최대 절전으로 바꿔서 한다고 알립니다(PW-02).
        replaced_impact = (await self._power_off.plan(action)).impact
        if replaced_impact is not None:
            return ActionSummary(title=title, impact=replaced_impact)

        if action in _SHUTDOWN_ACTIONS:
            impact = await self._open_apps_impact() + await self._running_jobs_impact()
            return ActionSummary(title=title, impact=impact)
        if action is PowerAction.LOCK:
            return ActionSummary(title=title)
        return ActionSummary(title=title, impact=_SUSPEND_IMPACT)

    async def _schedule(self, action: PowerAction, when: ScheduleTime) -> ToolOutput:
        """전원 동작을 그 시각의 전원 예약으로 맞춥니다."""
        title = _TITLES[action]
        try:
            view = await self._schedules.create_power_schedule(
                title=title, action=action, when=when
            )
        except ApiError as error:
            raise ToolError(_SCHEDULE_FAILED.format(detail=error.detail)) from error
        said = say_schedule_time(view.when.to_domain())
        text = _SCHEDULED.format(when=said, title=title, schedule_id=view.id)
        return ToolOutput(text=text, summary=f"{title} 예약 · {said}")

    def mismatch(self, arguments: dict[str, Any], request_text: str) -> str | None:
        """
        "프라이데이 종료", "프라이데이 재시작"처럼 PC를 가리키지 않은 말에는 PC를 끄거나 다시 시작하지 않습니다.

        이 검사가 없을 때 "프라이데이 종료"로 PC가 꺼진 적이 있습니다. 말에 PC를 가리키는 낱말이
        있으면("프라이데이, 컴퓨터 꺼 줘") 그대로 둡니다.
        """
        action = _action_of(arguments)
        if action not in _WHAT_USER_ASKED:
            return None
        if not mentions_friday(request_text) or _NAMES_THE_PC.search(request_text):
            return None
        return _NOT_THE_PC.format(what=_WHAT_USER_ASKED[action])

    async def run(self, arguments: dict[str, Any], context: ToolContext) -> ToolOutput:
        """호스트 에이전트에 전원 동작을 시키고, 언제 하는지를 돌려줍니다. 때를 적었으면 예약합니다."""
        action = _action_of(arguments)
        if action is None:
            raise ToolError(_BAD_ACTION)
        when = self._when_of(arguments, context.now)
        if when is not None:
            return await self._schedule(action, when)

        plan = await self._power_off.plan(action)
        try:
            outcome = await self._power_off.run(plan, timeout_seconds=_SECONDS)
        except HostControlError as error:
            raise ToolError(_HOST_FAILED.format(detail=error.detail)) from error

        # 실제로 받아들인 동작으로 답합니다. 종료를 최대 절전으로 바꿨으면 그 까닭을 함께 적습니다.
        result = outcome.data
        if result.action is PowerAction.LOCK:
            return ToolOutput(text=_LOCKED, summary=_TITLES[result.action])
        delay = _delay_text(result.delay_seconds)
        text = f"{delay} {_ACCEPTED[result.action]}"
        if outcome.note is not None:
            text += _TELL_WHY.format(note=outcome.note)
        text += _AFTER_ACCEPTED
        return ToolOutput(text=text, summary=f"{_TITLES[result.action]} · {delay}")
