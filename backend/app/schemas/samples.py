"""
@file samples.py
@description 피드백(SVC-FB) — 학습 표본 API의 요청과 응답 모양입니다(TR-11).
@module backend.app.schemas.samples

학습 데이터 창(FW-08)의 후보, 확정, 제외 탭이 쓰는 값입니다. 상태와 까닭은 부호로만 보내고,
화면에 보일 문구는 웹이 고릅니다.
"""

import uuid
from datetime import datetime
from typing import Annotated, Self

from pydantic import BaseModel, ConfigDict, StringConstraints, model_validator

from backend.app.schemas.feedback import CorrectedToolCall
from shared.domain.auto_score import AutoSignal
from shared.domain.feedback import (
    MAX_CORRECTION_CHARACTERS,
    ExclusionReason,
    FeedbackKind,
    ReasonTag,
    SampleDecider,
    SampleStatus,
    ScoreOrigin,
)

_CorrectedText = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=MAX_CORRECTION_CHARACTERS),
]

# 고친 답을 함께 적을 수 있는 상태. 고친 글이 표본의 답이 됩니다.
_STATUSES_TAKING_CORRECTION = frozenset({SampleStatus.CONFIRMED, SampleStatus.EVAL})


class _Schema(BaseModel):
    """API 모양의 공통 설정."""

    model_config = ConfigDict(frozen=True, extra="forbid")


class SampleView(_Schema):
    """
    학습 표본 하나.

    @param id: 표본의 번호
    @param message_id: 답의 번호
    @param conversation_id: 답이 든 대화
    @param status: 상태(후보, 확정, 제외, 평가 문항)
    @param decided_by: 상태를 누가 정했는지
    @param score: 표본의 점수. 고친 답이 있으면 1.0
    @param origin: 점수를 누가 매겼는지. 사용자가 평가를 남겼으면 사용자, 아니면 자동 신호나 채점 모델
    @param kind: 평가인지 고친 답인지
    @param question: 사용자가 한 말
    @param answer: 프라이데이가 한 원래의 답
    @param corrected_text: 고친 답. 없으면 None
    @param corrected_tool_call: 고친 답과 함께 남긴 올바른 도구 호출(TR-09). 없으면 None
    @param reason_tags: 이유 태그
    @param needs_review: 밖에서 읽은 글이 든 턴인지
    @param can_confirm: 고친 답을 적지 않고도 확정할 수 있는지(점수가 기준 이상이거나 고친 답이 있음)
    @param exclusion_reason: 제외한 까닭
    @param signals: 턴에서 읽은 자동 신호(TR-10). 자동 점수를 매긴 적이 없으면 비어 있습니다.
    @param auto_score: 자동 점수. 매긴 적이 없으면 None
    @param auto_origin: 자동 점수를 누가 매겼는지(자동 신호, 채점 모델). 매긴 적이 없으면 None
    @param judge_reason: 채점 모델이 적은 이유. 없으면 None
    @param answered_at: 답한 시각
    @param updated_at: 표본이 마지막으로 바뀐 시각
    """

    id: uuid.UUID
    message_id: uuid.UUID
    conversation_id: uuid.UUID
    status: SampleStatus
    decided_by: SampleDecider
    score: float
    origin: ScoreOrigin
    kind: FeedbackKind
    question: str
    answer: str
    corrected_text: str | None
    corrected_tool_call: CorrectedToolCall | None = None
    reason_tags: list[ReasonTag]
    needs_review: bool
    can_confirm: bool
    exclusion_reason: ExclusionReason | None
    signals: list[AutoSignal]
    auto_score: float | None
    auto_origin: ScoreOrigin | None
    judge_reason: str | None
    answered_at: datetime
    updated_at: datetime


class SampleCounts(_Schema):
    """상태마다 표본의 수. 기록하지 않는 대화의 것은 세지 않습니다."""

    candidate: int
    confirmed: int
    excluded: int
    eval: int


class SampleList(_Schema):
    """
    학습 표본 목록.

    @param items: 고른 상태의 표본(가장 나중에 바뀐 것부터)
    @param counts: 상태마다의 수
    """

    items: list[SampleView]
    counts: SampleCounts


class SampleDecisionBody(_Schema):
    """
    검토 화면에서 표본에 내리는 결정.

    @param status: 옮길 상태
    @param corrected_text: 고친 답. 확정하거나 평가 문항으로 보낼 때만 적을 수 있습니다.
    """

    status: SampleStatus
    corrected_text: _CorrectedText | None = None

    @model_validator(mode="after")
    def _correction_only_when_kept(self) -> Self:
        has_correction = self.corrected_text is not None
        if has_correction and self.status not in _STATUSES_TAKING_CORRECTION:
            raise ValueError("고친 답은 확정하거나 평가 문항으로 보낼 때만 적을 수 있습니다")
        return self
