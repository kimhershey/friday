"""
@file feedback.py
@description 피드백(SVC-FB) — 답의 평가와 고친 답 API의 요청과 응답 모양입니다.
@module backend.app.schemas.feedback

대화 화면의 평가 단추와 학습 데이터 창(FW-08)이 쓰는 값입니다. 종류와 이유는 부호로만 보내고,
화면에 보일 문구는 웹이 고릅니다.
"""

import uuid
from datetime import datetime
from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from shared.domain.feedback import (
    MAX_CORRECTION_CHARACTERS,
    MAX_REASON_TAGS,
    FeedbackKind,
    ReasonTag,
    ScoreOrigin,
)

_CorrectedText = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=MAX_CORRECTION_CHARACTERS),
]


class _Schema(BaseModel):
    """API 모양의 공통 설정."""

    model_config = ConfigDict(frozen=True, extra="forbid")


class FeedbackBody(_Schema):
    """
    답 하나에 남기는 피드백. `rating`, `score`, `corrected_text` 가운데 하나만 적습니다.

    @param rating: 좋음이나 나쁨
    @param score: 0에서 1 사이의 점수
    @param corrected_text: 고친 답. 원래의 답에는 나쁨이 매겨집니다.
    @param reason_tags: 이유 태그. 같은 것을 두 번 적을 수 없습니다.
    """

    rating: Literal["good", "bad"] | None = None
    score: Annotated[float, Field(ge=0.0, le=1.0)] | None = None
    corrected_text: _CorrectedText | None = None
    reason_tags: Annotated[list[ReasonTag], Field(max_length=MAX_REASON_TAGS)] = Field(
        default_factory=list
    )

    @model_validator(mode="after")
    def _exactly_one_kind(self) -> Self:
        given = [self.rating is not None, self.score is not None, self.corrected_text is not None]
        if sum(given) != 1:
            raise ValueError("rating, score, corrected_text 가운데 하나만 적어야 합니다")
        if len(set(self.reason_tags)) != len(self.reason_tags):
            raise ValueError("같은 이유 태그를 두 번 적을 수 없습니다")
        return self


class FeedbackView(_Schema):
    """
    답 하나의 지금 피드백.

    @param message_id: 평가한 답의 번호
    @param turn_index: 그 답의 턴
    @param kind: 평가인지 고친 답인지
    @param score: 원래의 답에 매긴 점수(0에서 1)
    @param origin: 점수를 누가 매겼는지
    @param corrected_text: 고친 답. 평가만 했으면 None
    @param needs_review: 밖에서 읽은 글이 든 턴이라, 학습 표본으로 쓰기 전에 확인이 필요한지
    """

    message_id: uuid.UUID
    turn_index: int
    kind: FeedbackKind
    score: float
    origin: ScoreOrigin
    corrected_text: str | None
    reason_tags: list[ReasonTag]
    needs_review: bool
    created_at: datetime


class FeedbackList(_Schema):
    """
    대화 하나의 피드백.

    @param items: 답마다 지금의 피드백 하나(턴의 순서). 거둔 것은 들어 있지 않습니다.
    @param collection: 피드백을 모으는 중인지(전체 설정). 꺼져 있으면 화면이 평가 단추를 감춥니다.
    @param recorded: 이 대화를 모아도 되는지. False면 기록하지 않는 대화라 평가를 받지 않습니다.
    """

    items: list[FeedbackView]
    collection: bool
    recorded: bool


class FeedbackSettingsView(_Schema):
    """
    피드백 설정.

    @param collection: 평가와 고친 답을 모을지
    @param exclude_sensitive_tools: 민감하다고 표시한 도구의 결과를 학습 데이터에서 뺄지(TR-13)
    @param auto_judge: 평가가 없는 답을 쉬는 시간에 이 PC의 모델로 채점할지(TR-10)
    """

    collection: bool
    exclude_sensitive_tools: bool
    auto_judge: bool


class FeedbackSettingsBody(_Schema):
    """
    피드백 설정에서 바꿀 값. 적지 않은 값은 그대로 둡니다.

    @param collection: 평가와 고친 답을 모을지
    @param exclude_sensitive_tools: 민감하다고 표시한 도구의 결과를 학습 데이터에서 뺄지
    @param auto_judge: 평가가 없는 답을 쉬는 시간에 이 PC의 모델로 채점할지
    """

    collection: bool | None = None
    exclude_sensitive_tools: bool | None = None
    auto_judge: bool | None = None


class CollectedClearView(_Schema):
    """
    모은 기록을 지운 결과(TR-13).

    @param samples: 지운 학습 표본의 수(후보, 확정, 제외를 모두)
    @param feedback: 지운 평가와 고친 답의 수
    @param inputs: 지운 입력 기록(모델에 넣은 입력의 전문)의 수
    """

    samples: int
    feedback: int
    inputs: int
