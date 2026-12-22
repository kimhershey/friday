"""
@file schedule_tools.py
@description 내장 도구(SVC-BLT) — 알람, 알림, 명령 예약을 보고 만들고 고치고 지우는 도구입니다(SC-01, SC-03, SC-04).
@module backend.app.tools.schedule_tools

때는 사용자가 말한 그대로("내일 아침 7시", "10분 뒤", "매주 월요일 9시") 받아 규칙으로 읽습니다.
읽은 때를 결과에 적어 주므로, 모델이 그대로 말해 사용자가 잘못 읽힌 것을 바로 알 수 있습니다.
보기는 조회(0등급), 알람과 알림을 만들고 고치고 지우기는 가벼운 변경(1등급), 명령 예약 만들기는 승인(2등급)입니다.
"""

import re
import uuid
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

from backend.app.core.errors import ApiError
from backend.app.schemas.schedules import (
    ScheduleCreateBody,
    ScheduleUpdateBody,
    ScheduleView,
    ScheduleWhen,
)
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
from shared.domain.schedule_phrases import parse_time_phrase, say_moment, say_schedule_time
from shared.domain.schedules import (
    MAX_SCHEDULE_COMMAND_CHARACTERS,
    MAX_SCHEDULE_TITLE_CHARACTERS,
    MAX_UNATTENDED_GRADE,
    ScheduleKind,
    ScheduleTime,
)
from shared.domain.tools import PermissionGrade, ToolGroup

# 목록으로 돌려주는 최대 건수.
_MAX_RESULTS = 30
# 때를 적는 말의 최대 글자 수.
_MAX_WHEN_CHARACTERS = 100

_KIND_NAMES = {
    ScheduleKind.ALARM: "알람",
    ScheduleKind.REMINDER: "알림",
    ScheduleKind.COMMAND: "명령 예약",
    ScheduleKind.POWER: "전원 예약",
}
_CREATABLE_KINDS = (ScheduleKind.ALARM, ScheduleKind.REMINDER, ScheduleKind.COMMAND)
_DEFAULT_ALARM_TITLE = "알람"

REASON_COMMAND = "명령 예약은 그 시각에 사람이 없어도 수행하므로 확인을 받습니다."

_NOT_FOUND = "그런 예약이 없습니다. list_schedules로 번호를 다시 확인하세요."
_WHEN_HINT = (
    "'내일 오전 7시', '12월 5일 오후 3시 30분', '매주 월요일 오전 9시', '평일 오전 7시', '10분 뒤'처럼 "
    "날짜와 시각을 함께 적어 다시 부르거나, 사용자에게 언제인지 되물으세요."
)
_ERROR_TEXTS = {
    "schedule_not_found": _NOT_FOUND,
    "schedule_time_passed": "이미 지난 때입니다. 앞으로 올 때를 사용자에게 되물으세요.",
    "schedule_limit_reached": "예약이 너무 많아 더 만들 수 없습니다. 쓰지 않는 예약을 먼저 지워야 합니다.",
}


def _tool_error(error: ApiError) -> ToolError:
    """서비스의 오류를 모델에 돌려줄 글로 바꿉니다."""
    return ToolError(_ERROR_TEXTS.get(error.code, error.detail))


def _parse_id(value: Any) -> uuid.UUID:
    """예약의 번호를 읽습니다."""
    try:
        return uuid.UUID(str(value))
    except ValueError as error:
        raise ToolError(_NOT_FOUND) from error


def _read_when(text: Any, now: datetime, kind: ScheduleKind) -> ScheduleTime:
    """
    때를 적은 말을 읽습니다. 깨우는 알람은 오전과 오후를 말하지 않은 시각을 말한 그대로 읽습니다.

    @raises ToolError: 때를 읽지 못했거나 이미 지난 때일 때
    """
    phrase = str(text).strip()
    spec = parse_time_phrase(phrase, now, prefer_morning=kind is ScheduleKind.ALARM)
    if spec is None:
        raise ToolError(f"'{phrase}'에서 앞으로 올 때를 읽지 못했습니다. {_WHEN_HINT}")
    return spec


def _line(view: ScheduleView, service: ScheduleService) -> str:
    """예약 하나를 한 줄로 적습니다."""
    parts = [
        f'[{view.id}] {_KIND_NAMES[view.kind]} "{view.title}"',
        say_schedule_time(view.when.to_domain()),
    ]
    if view.command is not None:
        parts.append(f"그 시각에 프라이데이가 할 일: {view.command}")
    if not view.is_enabled:
        parts.append("꺼짐")
    elif view.next_run_at is not None:
        parts.append(f"다음 {say_moment(view.next_run_at.astimezone(service.zone))}")
    return "- " + " · ".join(parts)


def _read_grade(value: Any) -> PermissionGrade:
    """
    명령 예약에 허락할 등급을 읽습니다. 비우면 조회만(0등급)입니다.

    @param value: 모델이 적은 값
    @returns: 0~2등급
    @raises ToolError: 정수가 아니거나 범위를 벗어났을 때
    """
    if value is None:
        return PermissionGrade.READ
    is_integer = isinstance(value, int) and not isinstance(value, bool)
    if not is_integer or not 0 <= value <= MAX_UNATTENDED_GRADE:
        raise ToolError(f"grade는 0부터 {MAX_UNATTENDED_GRADE}까지의 정수로 적습니다.")
    return PermissionGrade(value)


# "○○라고 알려 줘", "○○하라고 말해 줘"처럼 무엇을 알려 달라는 요청. 이런 말은 알림(reminder)입니다.
_TELL_ME_REQUEST = re.compile(
    r"(?:라고|다고)\s*(?:알려|말해|일러)\s*(?:줘|주세요|주십시오|줄래|주라|달라)"
)
# 모델이 command에 옮겨 적은 "…라고 알려 줘"의 꼬리. 알림의 이름에서는 뗍니다.
_TELL_ME_TAIL = re.compile(r"(?:이)?(?:라고|다고)\s*(?:알려|말해|일러)\s*\S*\s*$")
# 지난 때를 가리키는 말. 요청에 있으면 예약을 만들지 않고 되묻게 합니다.
_PAST_WORDS = ("어제", "그저께", "그제", "엊그제", "지난주", "지난달", "작년")
_PAST_REQUEST = (
    "사용자가 말한 '{word}'는 이미 지난 때라 예약을 만들지 않았습니다. 때를 바꿔 다시 부르지 말고, "
    "지난 때로는 맞출 수 없다고 알린 뒤 앞으로 올 때를 사용자에게 되물으세요."
)
# 지울 대상을 알 수 없을 때 모델에 돌려줄 글.
_DELETE_TARGET_HINT = (
    "지울 것을 알 수 없습니다. 한 건이면 schedule_id에 번호를, 전부면 schedule_id 없이 all을 true로 넣어 "
    "다시 부르세요."
)
# 지운 뒤에도 남은 것이 있을 때 모델에 덧붙이는 글. '모두 지웠다'고 말하지 않게 합니다.
_STILL_LEFT = (
    "남은 것 {count}건. 아직 남아 있으므로 '모두 지웠다'고 말하지 마세요. 사용자가 전부 지우라고 했으면 "
    "all을 true로 넣어 한 번 더 부르세요."
)


def _remaining_text(remaining: int) -> str:
    """지운 뒤에 남은 예약의 수를 모델에 알릴 글로 적습니다."""
    if remaining == 0:
        return "남은 것 0건(맞춰 둔 것이 이제 없습니다)."
    return _STILL_LEFT.format(count=remaining)


_ID_NOT_FOR_USER = " (바꾸거나 지울 때 쓰는 번호입니다. 사용자에게는 말하지 마세요.)"


def _name(view: ScheduleView) -> str:
    """예약을 가리키는 말(예: 알람 "기상")."""
    return f'{_KIND_NAMES[view.kind]} "{view.title}"'


# 명령 예약이 그 시각에 사람 없이 해도 되는 동작의 범위. 승인 창과 모델에 보이는 글입니다.
_GRADE_SCOPES = {
    PermissionGrade.READ: "찾아보기와 읽기 같은 조회(0등급)만 합니다",
    PermissionGrade.LIGHT: (
        "파일·폴더 만들기와 옮기기, 프로그램 열기 같은 가벼운 변경(1등급)까지 묻지 않고 합니다"
    ),
    PermissionGrade.REVERSIBLE: (
        "셸 명령, 휴지통으로 지우기 같은 되돌릴 수 있는 변경(2등급)까지 묻지 않고 합니다"
    ),
}
# 승인 창에 덧붙이는, 정한 등급을 넘을 때의 동작.
_OVER_GRADE = "그보다 높은 동작이 필요해지면 그 자리에서 멈추고 하지 못했다고 남깁니다."
# 조회만 하는 명령 예약을 만들었을 때 모델에 덧붙이는 글. 사용자에게 그대로 알리게 합니다.
_READ_ONLY_COMMAND = (
    "[알림] 이 명령 예약은 그 시각에 조회만 합니다. 시킨 일에 파일을 만들거나 바꾸기, 프로그램 열기, "
    "명령 실행처럼 무엇을 바꾸는 일이 들어 있으면 그 시각에 멈춥니다. 그런 일이 필요하면 이 예약을 "
    "지우고 grade를 정해 다시 만들어야 한다고 사용자에게 알려 주세요."
)


class ListSchedulesTool(Tool):
    """예약을 알아보는 도구."""

    def __init__(self, *, schedules: ScheduleService) -> None:
        self._schedules = schedules
        self._spec = ToolSpec(
            name="list_schedules",
            title="알람과 예약 보기",
            description=(
                "맞춰 둔 알람, 알림, 명령 예약을 번호와 함께 알려 줍니다. kind를 적으면 그 종류만 봅니다. "
                "알람이나 예약을 고치거나 지우기 전에 번호를 알아볼 때도 씁니다."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "kind": {
                        "type": "string",
                        "enum": [kind.value for kind in ScheduleKind],
                        "description": "이 종류만. 비우면 전부",
                    }
                },
                "additionalProperties": False,
            },
            base_grade=PermissionGrade.READ,
            group=ToolGroup.SCHEDULES,
            unattended_allowed=True,
        )

    @property
    def spec(self) -> ToolSpec:
        """도구의 등록 항목."""
        return self._spec

    async def run(self, arguments: dict[str, Any], context: ToolContext) -> ToolOutput:
        """예약을 먼저 돌아오는 것부터 알려 줍니다."""
        kind = arguments.get("kind")
        kinds = [ScheduleKind(kind)] if kind else None
        found = await self._schedules.list_schedules(kinds=kinds)
        items = found.items[:_MAX_RESULTS]
        if not items:
            return ToolOutput(text="맞춰 둔 것이 없습니다.", summary="0건")

        lines = [_line(item, self._schedules) for item in items]
        return ToolOutput(text="\n".join(lines), summary=f"{len(items)}건")


class CreateScheduleTool(Tool):
    """
    알람, 알림, 명령 예약을 만드는 도구.

    @param schedules: 예약 서비스
    @param now: 지금 시각(UTC)을 주는 함수. 승인 내용을 만들 때 씁니다.
    """

    def __init__(
        self,
        *,
        schedules: ScheduleService,
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._schedules = schedules
        self._now = now
        self._spec = ToolSpec(
            name="create_schedule",
            title="알람과 예약 만들기",
            description=(
                "알람, 타이머, 알림, 명령 예약을 만듭니다. kind는 alarm(대답할 때까지 울리는 알람과 타이머), "
                "reminder(그 시각에 할 일을 알려 줌), command(그 시각에 프라이데이가 일을 수행)입니다. "
                "'회의라고 알려 줘', '약 먹으라고 말해 줘'처럼 무엇을 알려 달라는 말은 reminder이고, title에 알려 줄 "
                "일을 넣습니다. command는 '뉴스를 요약해 줘'처럼 그 시각에 프라이데이가 해야 할 일이 있을 때만 씁니다. "
                "when에는 사용자가 말한 때를 그대로 넣습니다(예: '내일 아침 7시', '10분 뒤', '매주 월요일 9시', "
                "'평일 매일 7시'). 결과에 읽은 때가 적혀 있으니 사용자에게 그대로 말해 줍니다. "
                "명령 예약은 시킨 일에 필요한 등급을 grade로 함께 정합니다."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "kind": {
                        "type": "string",
                        "enum": [kind.value for kind in _CREATABLE_KINDS],
                        "description": "alarm, reminder, command 가운데 하나",
                    },
                    "when": {
                        "type": "string",
                        "description": "사용자가 말한 때. 되풀이하면 '매일', '평일', '매주 월요일'을 함께 적습니다.",
                        "minLength": 1,
                        "maxLength": _MAX_WHEN_CHARACTERS,
                    },
                    "title": {
                        "type": "string",
                        "description": "이름. 알림이면 알려 줄 일(예: '회의'), 타이머면 '타이머'",
                        "maxLength": MAX_SCHEDULE_TITLE_CHARACTERS,
                    },
                    "command": {
                        "type": "string",
                        "description": "kind가 command일 때 그 시각에 수행할 일(예: '오늘의 뉴스를 요약해 줘')",
                        "maxLength": MAX_SCHEDULE_COMMAND_CHARACTERS,
                    },
                    "wake_pc": {
                        "type": "boolean",
                        "description": "PC가 절전이나 최대 절전이어도 깨워서 할지. 비우면 알람만 깨웁니다.",
                    },
                    "grade": {
                        "type": "integer",
                        "minimum": 0,
                        "maximum": MAX_UNATTENDED_GRADE,
                        "description": (
                            "kind가 command일 때만: 그 시각에 사람 없이 해도 되는 동작의 가장 높은 등급. "
                            "0은 찾아보기와 읽기만, 1은 파일·폴더 만들기와 옮기기, 프로그램 열기, "
                            "2는 셸 명령과 휴지통으로 지우기까지. 시킨 일에 꼭 필요한 만큼만 적습니다. "
                            "사용자가 이 등급을 보고 승인합니다. 비우면 0입니다."
                        ),
                    },
                },
                "required": ["kind", "when"],
                "additionalProperties": False,
            },
            base_grade=PermissionGrade.LIGHT,
            group=ToolGroup.SCHEDULES,
        )

    @property
    def spec(self) -> ToolSpec:
        """도구의 등록 항목."""
        return self._spec

    def raise_grade(self, arguments: dict[str, Any]) -> GradeRaise | None:
        """명령 예약은 승인을 받게 올립니다."""
        if arguments.get("kind") == ScheduleKind.COMMAND.value:
            return GradeRaise(grade=PermissionGrade.REVERSIBLE, reason=REASON_COMMAND)
        return None

    def fit_to_request(self, arguments: dict[str, Any], request_text: str) -> dict[str, Any]:
        """
        "○○라고 알려 줘"를 명령 예약으로 만들려 하면 알림으로 바꿉니다.

        작은 모델은 "매주 월요일 9시에 회의라고 알려 줘"의 "알려 줘"를 그 시각에 수행할 일로 읽어 명령 예약을
        만들곤 합니다. 그러면 승인을 묻고 PC를 깨우는 타이머까지 걸립니다. 알려 달라는 말이 분명할 때만 바꿉니다.
        """
        if arguments.get("kind") != ScheduleKind.COMMAND.value:
            return arguments
        if _TELL_ME_REQUEST.search(request_text) is None:
            return arguments
        title = str(arguments.get("title") or "").strip()
        if not title:
            command = str(arguments.get("command") or "").strip()
            title = _TELL_ME_TAIL.sub("", command).strip(" \"'“”‘’")
        if not title:
            return arguments
        fitted = {key: value for key, value in arguments.items() if key not in ("command", "grade")}
        fitted["kind"] = ScheduleKind.REMINDER.value
        fitted["title"] = title[:MAX_SCHEDULE_TITLE_CHARACTERS]
        return fitted

    def mismatch(self, arguments: dict[str, Any], request_text: str) -> str | None:
        """
        사용자가 지난 때를 말했으면 만들지 않고 돌려보냅니다.

        "어제 3시에 알려 줘"에 작은 모델이 when을 "오늘 3시"로 바꿔 넣어 만들고는 "어제로 맞췄습니다"라고
        답하곤 했습니다. 지난 때를 가리키는 말이 요청에 있으면 앞으로 올 때를 되묻게 합니다.
        """
        for word in _PAST_WORDS:
            if word in request_text:
                return _PAST_REQUEST.format(word=word)
        return None

    def _body(self, arguments: dict[str, Any], now: datetime) -> ScheduleCreateBody:
        """
        인자에서 만들 예약을 읽습니다.

        @raises ToolError: 때를 읽지 못했거나, 종류에 필요한 값이 빠졌을 때
        """
        kind = ScheduleKind(arguments["kind"])
        local_now = now.astimezone(self._schedules.zone)
        spec = _read_when(arguments["when"], local_now, kind)
        title = str(arguments.get("title") or "").strip()
        command = str(arguments.get("command") or "").strip()

        # 종류마다 꼭 있어야 하는 값: 알림은 알려 줄 일, 명령 예약은 시킬 일.
        if kind is ScheduleKind.REMINDER and not title:
            raise ToolError("무엇을 알려 줄지 title에 적어 다시 부르세요.")
        if kind is ScheduleKind.COMMAND and not command:
            raise ToolError("그 시각에 수행할 일을 command에 적어 다시 부르세요.")
        if kind is not ScheduleKind.COMMAND and command:
            raise ToolError("command는 kind가 command일 때만 적습니다.")
        grade = _read_grade(arguments.get("grade"))
        if kind is not ScheduleKind.COMMAND and grade is not PermissionGrade.READ:
            raise ToolError("grade는 kind가 command일 때만 적습니다.")
        if not title:
            title = command[:MAX_SCHEDULE_TITLE_CHARACTERS] if command else _DEFAULT_ALARM_TITLE

        return ScheduleCreateBody(
            kind=kind,
            title=title,
            command=command or None,
            when=ScheduleWhen.from_domain(spec),
            wakes_pc=arguments.get("wake_pc"),
            unattended_grade=int(grade),
        )

    async def summarize(self, arguments: dict[str, Any]) -> ActionSummary:
        """무엇을 언제로 맞추는지 요약합니다."""
        body = self._body(arguments, self._now())
        when = say_schedule_time(body.when.to_domain())
        if body.command is None:
            return ActionSummary(
                title=f"{_KIND_NAMES[body.kind]} 맞추기",
                target=f"{body.title} · {when}",
                impact="예약 창에서 언제든 고치거나 지울 수 있습니다.",
            )
        scope = _GRADE_SCOPES[PermissionGrade(body.unattended_grade)]
        return ActionSummary(
            title="명령 예약 만들기",
            target=when,
            impact=f"그 시각에 사람이 없어도 수행하며, {scope}. {_OVER_GRADE}",
            detail=body.command,
        )

    async def run(self, arguments: dict[str, Any], context: ToolContext) -> ToolOutput:
        """예약을 만들고, 읽은 때와 번호를 알려 줍니다."""
        body = self._body(arguments, context.now)
        try:
            view = await self._schedules.create_schedule(body)
        except ApiError as error:
            raise _tool_error(error) from error

        when = say_schedule_time(view.when.to_domain())
        # 번호는 바꾸거나 지울 때 쓰라고 알려 주되, 사용자에게 읽어 주지 않게 적어 둡니다.
        text = (
            f"{_name(view)}을(를) 맞췄습니다. 때: {when}. 사용자에게는 이 때를 그대로 말해 주세요. "
            f"번호: {view.id}{_ID_NOT_FOR_USER}"
        )
        # 조회만 하는 명령 예약이면, 바꾸는 일이 필요할 때 어떻게 하는지 사용자에게 알리게 적어 둡니다.
        if view.command is not None and view.unattended_grade == PermissionGrade.READ:
            text = f"{text}\n{_READ_ONLY_COMMAND}"
        return ToolOutput(text=text, summary=when)


class UpdateScheduleTool(Tool):
    """알람과 예약의 때, 이름, 켜짐을 고치는 도구."""

    def __init__(
        self,
        *,
        schedules: ScheduleService,
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._schedules = schedules
        self._now = now
        self._spec = ToolSpec(
            name="update_schedule",
            title="알람과 예약 고치기",
            description=(
                "맞춰 둔 알람이나 예약의 때나 이름을 고치거나, 끄고 켭니다. schedule_id에는 list_schedules가 "
                "알려 준 번호를 넣습니다. 고칠 것만 적습니다. 명령 예약이 수행할 일은 여기서 고칠 수 없으니, "
                "지우고 다시 만듭니다."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "schedule_id": {
                        "type": "string",
                        "description": "고칠 예약의 번호(list_schedules의 결과에 있는 값)",
                        "minLength": 1,
                        "maxLength": 64,
                    },
                    "when": {
                        "type": "string",
                        "description": "새로 맞출 때(예: '매일 오전 8시', '내일 오후 3시')",
                        "minLength": 1,
                        "maxLength": _MAX_WHEN_CHARACTERS,
                    },
                    "title": {
                        "type": "string",
                        "description": "새 이름",
                        "minLength": 1,
                        "maxLength": MAX_SCHEDULE_TITLE_CHARACTERS,
                    },
                    "enabled": {"type": "boolean", "description": "켜면 true, 끄면 false"},
                },
                "required": ["schedule_id"],
                "additionalProperties": False,
            },
            base_grade=PermissionGrade.LIGHT,
            group=ToolGroup.SCHEDULES,
        )

    @property
    def spec(self) -> ToolSpec:
        """도구의 등록 항목."""
        return self._spec

    async def _plan(
        self, arguments: dict[str, Any], now: datetime
    ) -> tuple[ScheduleView, ScheduleUpdateBody, list[str]]:
        """
        고칠 예약과 고칠 값, 사람이 읽는 바뀌는 점을 읽습니다.

        @raises ToolError: 없는 예약이거나, 고칠 것이 없거나, 때를 읽지 못했을 때
        """
        try:
            view = await self._schedules.get_schedule(_parse_id(arguments["schedule_id"]))
        except ApiError as error:
            raise _tool_error(error) from error

        values: dict[str, Any] = {}
        changes: list[str] = []
        # 때
        if arguments.get("when") is not None:
            local_now = now.astimezone(self._schedules.zone)
            spec = _read_when(arguments["when"], local_now, view.kind)
            values["when"] = ScheduleWhen.from_domain(spec)
            changes.append(f"때: {say_schedule_time(spec)}")
        # 이름
        title = str(arguments.get("title") or "").strip()
        if title:
            values["title"] = title
            changes.append(f"이름: {title}")
        # 켜짐
        if arguments.get("enabled") is not None:
            values["is_enabled"] = bool(arguments["enabled"])
            changes.append("켜기" if values["is_enabled"] else "끄기")

        if not values:
            raise ToolError("고칠 것(when, title, enabled)을 하나 이상 적어 다시 부르세요.")
        return view, ScheduleUpdateBody(**values), changes

    async def summarize(self, arguments: dict[str, Any]) -> ActionSummary:
        """어느 예약의 무엇을 고치는지 요약합니다."""
        view, _, changes = await self._plan(arguments, self._now())
        return ActionSummary(
            title=self._spec.title,
            target=_name(view),
            impact=", ".join(changes),
        )

    async def run(self, arguments: dict[str, Any], context: ToolContext) -> ToolOutput:
        """예약을 고치고, 고친 뒤의 때를 알려 줍니다."""
        view, body, changes = await self._plan(arguments, context.now)
        try:
            updated = await self._schedules.update_schedule(view.id, body)
        except ApiError as error:
            raise _tool_error(error) from error

        when = say_schedule_time(updated.when.to_domain())
        state = "켜져 있습니다" if updated.is_enabled else "꺼져 있습니다"
        text = f"{_name(updated)}을(를) 고쳤습니다. 때: {when}. 지금 {state}."
        return ToolOutput(text=text, summary=", ".join(changes))


class DeleteScheduleTool(Tool):
    """알람과 예약을 지우는 도구."""

    def __init__(self, *, schedules: ScheduleService) -> None:
        self._schedules = schedules
        self._spec = ToolSpec(
            name="delete_schedule",
            title="알람과 예약 지우기",
            description=(
                "맞춰 둔 알람이나 예약을 지웁니다. 한 건이면 schedule_id에 list_schedules가 알려 준 번호를 넣습니다. "
                "'모두 지워 줘', '전부 지워'처럼 전부를 지우라고 하면 schedule_id 없이 all을 true로 넣어 한 번에 "
                "지웁니다. 결과가 알려 주는 남은 건수를 그대로 말합니다. 잠깐 쉬게 하려면 지우지 말고 "
                "update_schedule로 끕니다."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "schedule_id": {
                        "type": "string",
                        "description": "지울 예약의 번호(list_schedules의 결과에 있는 값)",
                        "minLength": 1,
                        "maxLength": 64,
                    },
                    "all": {
                        "type": "boolean",
                        "description": "true면 맞춰 둔 것을 모두 지웁니다. schedule_id와 함께 쓰지 않습니다.",
                    },
                },
                "additionalProperties": False,
            },
            base_grade=PermissionGrade.LIGHT,
            group=ToolGroup.SCHEDULES,
        )

    @property
    def spec(self) -> ToolSpec:
        """도구의 등록 항목."""
        return self._spec

    async def _find(self, arguments: dict[str, Any]) -> ScheduleView:
        """지울 예약을 읽습니다."""
        try:
            return await self._schedules.get_schedule(_parse_id(arguments["schedule_id"]))
        except ApiError as error:
            raise _tool_error(error) from error

    async def _targets(self, arguments: dict[str, Any]) -> list[ScheduleView]:
        """
        지울 예약을 모읍니다. all이면 맞춰 둔 것 전부, 아니면 번호의 한 건입니다.

        @raises ToolError: 번호도 all도 없거나 둘 다 있을 때, 번호의 예약이 없을 때
        """
        wants_all = arguments.get("all") is True
        has_id = bool(arguments.get("schedule_id"))
        if wants_all == has_id:
            raise ToolError(_DELETE_TARGET_HINT)
        if not wants_all:
            return [await self._find(arguments)]
        found = await self._schedules.list_schedules(kinds=None)
        return list(found.items)

    async def _remaining(self) -> int:
        """지운 뒤에 남은 예약의 수."""
        found = await self._schedules.list_schedules(kinds=None)
        return len(found.items)

    async def summarize(self, arguments: dict[str, Any]) -> ActionSummary:
        """어느 예약을 지우려는지 요약합니다."""
        targets = await self._targets(arguments)
        if arguments.get("all") is True:
            return ActionSummary(
                title=self._spec.title,
                target=f"맞춰 둔 것 전부({len(targets)}건)",
                impact="지운 예약은 다시 만들어야 합니다.",
            )
        view = targets[0]
        return ActionSummary(
            title=self._spec.title,
            target=f"{_name(view)} · {say_schedule_time(view.when.to_domain())}",
            impact="지운 예약은 다시 만들어야 합니다.",
        )

    async def run(self, arguments: dict[str, Any], context: ToolContext) -> ToolOutput:
        """예약을 지우고, 무엇을 지웠는지와 남은 건수를 알려 줍니다."""
        targets = await self._targets(arguments)
        if not targets:
            return ToolOutput(text="맞춰 둔 것이 없어 지울 것이 없습니다.", summary="0건")

        # 1. 하나씩 지웁니다. 도중에 실패하면 거기까지 지운 것을 알립니다.
        deleted: list[str] = []
        for view in targets:
            try:
                await self._schedules.delete_schedule(view.id)
            except ApiError as error:
                if not deleted:
                    raise _tool_error(error) from error
                break
            when = say_schedule_time(view.when.to_domain())
            deleted.append(f"{_name(view)}({when})")

        # 2. 남은 수를 함께 알려, 다 지우지 않고 다 지웠다고 말하지 않게 합니다.
        remaining = await self._remaining()
        text = f"{', '.join(deleted)}을(를) 지웠습니다. 지운 것 {len(deleted)}건, {_remaining_text(remaining)}"
        return ToolOutput(text=text, summary=f"{len(deleted)}건 지움 · 남은 것 {remaining}건")
