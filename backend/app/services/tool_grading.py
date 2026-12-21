"""
@file tool_grading.py
@description 도구 게이트웨이(SVC-TOOL-03) — 도구 호출 하나의 권한 등급을 정하는 규칙입니다.
@module backend.app.services.tool_grading

등급은 도구의 기본 등급에서 시작해 올라가기만 합니다. 모델은 등급을 낮출 수 없습니다.
"""

from dataclasses import dataclass
from typing import Any

from backend.app.tools.base import Tool
from harness.parsing.sensitive_text import has_outbound_secret
from shared.domain.tools import ExecutionLocation, PermissionGrade, RequestChannel

# 외부에서 읽은 내용 뒤의 가벼운 변경을 확인으로 올릴 때 적는 까닭(WB-05).
EXTERNAL_CONTENT_REASON = "외부에서 읽은 내용이 있어, 바꾸는 동작은 확인을 받습니다."
# 외부에서 읽은 내용 뒤에 PC 밖과 통신하는 도구를 부를 때 적는 까닭(EX-03).
EXTERNAL_SEND_REASON = "외부에서 읽은 내용이 있어, PC 밖과 통신하는 도구는 확인을 받습니다."
# PC 밖으로 나가는 값에 비밀 값이 들었을 때 적는 까닭. 값 자체는 적지 않습니다.
OUTBOUND_LEAK_REASON = (
    "PC 밖으로 나가는 값에 비밀 값(키, 토큰, 비밀번호, 주민등록번호, 카드 번호)으로 보이는 글이 있어 "
    "보내지 않습니다. 그 값을 빼고 다시 하거나, 사용자에게 보내지 않았다고 알리세요."
)
# 그런 호출에 매기는 등급. 금지라서 승인을 묻지 않고 거부합니다.
OUTBOUND_LEAK_GRADE = PermissionGrade.FORBIDDEN
# 무인 실행에서 막을 때 적는 까닭.
UNATTENDED_TOOL_REASON = "사용자가 없는 무인 실행에서는 쓸 수 없는 도구입니다."
UNATTENDED_GRADE_REASON = (
    "사용자가 없는 무인 실행에서는 미리 허락한 등급을 넘는 동작을 하지 않습니다."
)
UNATTENDED_EXTERNAL_REASON = (
    "사용자가 없는 무인 실행에서는 외부에서 읽은 내용이 있으면 조회만 합니다."
)
# 금지 등급의 까닭을 도구가 알려 주지 않았을 때 적는 말.
FORBIDDEN_REASON = "금지 목록에 있는 동작입니다."


@dataclass(frozen=True)
class GradeDecision:
    """
    등급 판정의 결과.

    @param base: 도구의 기본 등급
    @param grade: 판정한 등급
    @param reasons: 기본 등급에서 올린 까닭들. 올리지 않았으면 비어 있습니다.
    @param masked_fields: 비밀 값으로 보여 활동 기록에서 가려야 하는 인자의 이름. 없으면 비어 있습니다.
    """

    base: PermissionGrade
    grade: PermissionGrade
    reasons: tuple[str, ...]
    masked_fields: frozenset[str] = frozenset()


def _texts_in(value: Any) -> list[str]:
    """인자 값 하나에 든 글을 모두 꺼냅니다. 목록과 객체는 안까지 봅니다."""
    if isinstance(value, str):
        return [value]
    if isinstance(value, dict):
        return [text for key, inner in value.items() for text in [str(key), *_texts_in(inner)]]
    if isinstance(value, list | tuple):
        return [text for inner in value for text in _texts_in(inner)]
    return []


def outbound_secret_fields(tool: Tool, arguments: dict[str, Any]) -> frozenset[str]:
    """
    PC 밖으로 나가는 인자 가운데 비밀 값으로 보이는 글이 든 것의 이름을 내줍니다.

    도구가 밖으로 나간다고 적어 둔 인자(검색어, 여는 주소)를 봅니다. PC 밖과 통신하는 MCP 서버의 도구는
    어느 인자가 나가는지 알 수 없어 모든 인자를 봅니다.

    @param tool: 부르려는 도구
    @param arguments: 형식 검증을 마친 인자
    @returns: 비밀 값이 든 인자의 이름. 없으면 비어 있습니다.
    """
    spec = tool.spec
    watched = arguments.keys() if spec.sends_external else spec.outbound_fields
    return frozenset(
        name
        for name in watched
        if name in arguments
        and any(has_outbound_secret(text) for text in _texts_in(arguments[name]))
    )


def decide_grade(
    tool: Tool, arguments: dict[str, Any], *, after_external_content: bool
) -> GradeDecision:
    """
    도구 호출 하나의 등급을 정합니다.

    @param tool: 부르려는 도구
    @param arguments: 형식 검증을 마친 인자
    @param after_external_content: 이 턴에서 외부 내용(웹, 파일, 화면에서 읽은 글)을 읽었는지
    @returns: 기본 등급, 판정한 등급, 올린 까닭
    """
    base = tool.spec.base_grade
    grade = base
    reasons: list[str] = []

    # 인자에 따른 올림: 도구가 내린 등급이 기본보다 높을 때만 받아들입니다.
    raised = tool.raise_grade(arguments)
    if raised is not None and raised.grade > grade:
        grade = raised.grade
        reasons.append(raised.reason)

    # 밖으로 나가는 값에 비밀 값이 들었으면 보내지 않습니다. 읽은 글 속의 지시로 키나 비밀번호가
    # 검색어나 주소에 실려 나가는 일을 막습니다.
    masked_fields = outbound_secret_fields(tool, arguments)
    if masked_fields and grade < OUTBOUND_LEAK_GRADE:
        grade = OUTBOUND_LEAK_GRADE
        reasons.append(OUTBOUND_LEAK_REASON)

    # 외부 내용을 읽은 뒤에 PC 밖과 통신하는 도구를 부르면 조회라도 확인을 받습니다.
    # 읽은 글 속의 지시로 다른 곳에서 얻은 자료가 밖으로 나가는 일을 막습니다.
    is_below_approval = grade < PermissionGrade.REVERSIBLE
    if after_external_content and tool.spec.sends_external and is_below_approval:
        grade = PermissionGrade.REVERSIBLE
        reasons.append(EXTERNAL_SEND_REASON)

    # 외부 내용을 읽은 뒤의 가벼운 변경은 확인을 받습니다. 읽은 글 속의 지시로 움직이는 일을 막습니다.
    # 보는 화면을 옮기기만 하는 동작(링크 이동, 검색)은 읽기와 같아서 올리지 않습니다.
    is_light_change = grade is PermissionGrade.LIGHT and not tool.only_moves_view(arguments)
    if after_external_content and is_light_change:
        grade = PermissionGrade.REVERSIBLE
        reasons.append(EXTERNAL_CONTENT_REASON)

    return GradeDecision(
        base=base, grade=grade, reasons=tuple(reasons), masked_fields=masked_fields
    )


def is_offered_unattended(tool: Tool, allowed: PermissionGrade) -> bool:
    """
    무인 실행에서 모델에 알려 줄 도구인지 봅니다(SC-04).

    조회만 허락한 예약은 사람이 없어도 되는 것으로 표시해 둔 도구만 씁니다. 1등급 이상을 허락한 예약은
    기본 등급이 그 안에 드는 내장 도구를 더 씁니다. MCP 서버의 도구는 바깥 프로그램이라 쓰지 않습니다.

    @param tool: 도구
    @param allowed: 예약에 허락해 둔 가장 높은 등급
    @returns: 알려 줘도 되면 True
    """
    if tool.spec.unattended_allowed:
        return True
    if allowed < PermissionGrade.LIGHT or tool.spec.location is ExecutionLocation.MCP:
        return False
    return tool.spec.base_grade <= allowed


def is_listed_unattended(tool: Tool) -> bool:
    """
    무인 실행에서 모델에 알려 줄 도구인지 봅니다. 허락한 등급을 넘는 내장 도구도 알려 줍니다.

    알려 주지 않으면 모델은 할 수 없는 일을 했다고 지어낼 수 있습니다. 알려 준 도구를 부르면
    게이트웨이가 등급대로 거부하고, 무인 수행은 그 거부를 보고 실패로 남깁니다(SC-04).
    MCP 서버의 도구는 바깥 프로그램이라 알려 주지 않습니다.

    @param tool: 도구
    @returns: 알려 주면 True
    """
    return tool.spec.location is not ExecutionLocation.MCP


def refusal_reason(
    tool: Tool,
    decision: GradeDecision,
    channel: RequestChannel,
    *,
    unattended_grade: PermissionGrade = PermissionGrade.READ,
    after_external_content: bool = False,
) -> str | None:
    """
    승인을 묻지 않고 거부해야 하는 호출이면 그 까닭을 내줍니다.

    @param tool: 부르려는 도구
    @param decision: 등급 판정의 결과
    @param channel: 요청한 길
    @param unattended_grade: 무인 실행에서 써도 되는 가장 높은 등급. 예약에 허락해 둔 값입니다.
    @param after_external_content: 이 턴에서 외부 내용을 읽었는지
    @returns: 거부하는 까닭. 거부하지 않으면 None
    """
    # 4등급은 누가 요청해도 수행하지 않습니다.
    if decision.grade is PermissionGrade.FORBIDDEN:
        return decision.reasons[-1] if decision.reasons else FORBIDDEN_REASON

    if channel is not RequestChannel.UNATTENDED:
        return None

    # 무인 실행: 승인을 받을 수 없으므로, 예약에 허락해 둔 등급까지만 묻지 않고 수행합니다.
    if not is_offered_unattended(tool, unattended_grade):
        return UNATTENDED_TOOL_REASON
    # 외부에서 읽은 글 속의 지시로 움직이는 일을 막습니다. 허락한 등급이 높아도 조회만 합니다.
    if after_external_content and decision.grade >= PermissionGrade.LIGHT:
        return UNATTENDED_EXTERNAL_REASON
    if decision.grade > unattended_grade:
        return UNATTENDED_GRADE_REASON
    return None
