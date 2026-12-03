"""
@file tool_grading.py
@description 도구 게이트웨이(SVC-TOOL-03) — 도구 호출 하나의 권한 등급을 정하는 규칙입니다.
@module backend.app.services.tool_grading

등급은 도구의 기본 등급에서 시작해 올라가기만 합니다. 모델은 등급을 낮출 수 없습니다.
"""

from dataclasses import dataclass
from typing import Any

from backend.app.tools.base import Tool
from shared.domain.tools import PermissionGrade, RequestChannel

# 외부에서 읽은 내용 뒤의 가벼운 변경을 확인으로 올릴 때 적는 까닭(WB-05).
EXTERNAL_CONTENT_REASON = "외부에서 읽은 내용이 있어, 바꾸는 동작은 확인을 받습니다."
# 외부에서 읽은 내용 뒤에 PC 밖과 통신하는 도구를 부를 때 적는 까닭(EX-03).
EXTERNAL_SEND_REASON = "외부에서 읽은 내용이 있어, PC 밖과 통신하는 도구는 확인을 받습니다."
# 무인 실행에서 막을 때 적는 까닭.
UNATTENDED_TOOL_REASON = "사용자가 없는 무인 실행에서는 쓸 수 없는 도구입니다."
UNATTENDED_GRADE_REASON = "사용자가 없는 무인 실행에서는 승인이 필요한 동작을 하지 않습니다."
# 금지 등급의 까닭을 도구가 알려 주지 않았을 때 적는 말.
FORBIDDEN_REASON = "금지 목록에 있는 동작입니다."


@dataclass(frozen=True)
class GradeDecision:
    """
    등급 판정의 결과.

    @param base: 도구의 기본 등급
    @param grade: 판정한 등급
    @param reasons: 기본 등급에서 올린 까닭들. 올리지 않았으면 비어 있습니다.
    """

    base: PermissionGrade
    grade: PermissionGrade
    reasons: tuple[str, ...]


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

    return GradeDecision(base=base, grade=grade, reasons=tuple(reasons))


def refusal_reason(tool: Tool, decision: GradeDecision, channel: RequestChannel) -> str | None:
    """
    승인을 묻지 않고 거부해야 하는 호출이면 그 까닭을 내줍니다.

    @param tool: 부르려는 도구
    @param decision: 등급 판정의 결과
    @param channel: 요청한 길
    @returns: 거부하는 까닭. 거부하지 않으면 None
    """
    # 4등급은 누가 요청해도 수행하지 않습니다.
    if decision.grade is PermissionGrade.FORBIDDEN:
        return decision.reasons[-1] if decision.reasons else FORBIDDEN_REASON

    if channel is not RequestChannel.UNATTENDED:
        return None

    # 무인 실행: 허용된 도구의 0·1등급 동작만 합니다. 등록 때 승인받은 2등급은 예약 단계에서 엽니다.
    if not tool.spec.unattended_allowed:
        return UNATTENDED_TOOL_REASON
    if decision.grade >= PermissionGrade.REVERSIBLE:
        return UNATTENDED_GRADE_REASON
    return None
