"""
@file dataset_exports.py
@description 피드백(SVC-FB) — 학습 데이터 내보내기 API의 요청과 응답 모양입니다(TR-06, TR-12).
@module backend.app.schemas.dataset_exports

학습 데이터 창(FW-08)의 내보내기 탭이 쓰는 값입니다. 가린 것의 종류는 부호로만 보내고,
화면에 보일 문구는 웹이 고릅니다. 가린 부분의 원래 글은 응답에 담지 않습니다.
"""

import uuid
from typing import Annotated, Self

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from shared.privacy.scan import (
    MAX_PHRASE_CHARACTERS,
    MAX_PHRASES,
    MIN_PHRASE_CHARACTERS,
    MaskKind,
)

_Phrase = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True,
        min_length=MIN_PHRASE_CHARACTERS,
        max_length=MAX_PHRASE_CHARACTERS,
    ),
]


class _Schema(BaseModel):
    """API 모양의 공통 설정."""

    model_config = ConfigDict(frozen=True, extra="forbid")


class MaskSegmentView(_Schema):
    """
    가린 글의 한 토막.

    @param text: 그대로 둔 글. 가린 토막이면 묶음에 적힐 꼬리표
    @param mask: 가린 것의 종류. 그대로 둔 토막이면 None
    """

    text: str
    mask: MaskKind | None


class PreviewItemView(_Schema):
    """
    가릴 곳이 있는 표본 하나의 미리 보기.

    @param sample_id: 표본의 번호. 이 표본을 뺄 때 씁니다.
    @param question: 사용자가 한 말을 가린 토막들
    @param answer: 표본의 답(고친 답이 있으면 고친 글)을 가린 토막들
    @param mask_count: 이 표본에서 가린 곳의 수
    """

    sample_id: uuid.UUID
    question: list[MaskSegmentView]
    answer: list[MaskSegmentView]
    mask_count: int


class ExportPreviewView(_Schema):
    """
    내보내기 전의 미리 보기.

    @param sample_count: 확정한 표본의 수
    @param scanned_count: 그 가운데 검사한 수. 표본이 아주 많으면 가장 나중의 것만 검사합니다.
    @param flagged_count: 검사한 표본 가운데 가릴 곳이 있는 표본의 수
    @param mask_total: 가릴 곳의 수
    @param mask_counts: 종류마다 가릴 곳의 수
    @param items: 가릴 곳이 있는 표본(가장 나중에 바뀐 것부터, 정해 둔 수까지)
    """

    sample_count: int
    scanned_count: int
    flagged_count: int
    mask_total: int
    mask_counts: dict[MaskKind, int]
    items: list[PreviewItemView]


class MaskedPhrasesView(_Schema):
    """
    사용자가 등록한 가릴 문구.

    @param phrases: 문구들(등록한 순서)
    """

    phrases: list[str]


class MaskedPhrasesBody(_Schema):
    """가릴 문구를 통째로 바꿀 때의 값. 같은 문구를 두 번 적을 수 없습니다."""

    phrases: Annotated[list[_Phrase], Field(max_length=MAX_PHRASES)]

    @model_validator(mode="after")
    def _no_duplicates(self) -> Self:
        if len(set(self.phrases)) != len(self.phrases):
            raise ValueError("같은 문구를 두 번 적을 수 없습니다")
        return self
