"""
@file dataset_exports.py
@description 피드백(SVC-FB) — 학습 데이터 내보내기 API의 요청과 응답 모양입니다(TR-06, TR-12).
@module backend.app.schemas.dataset_exports

학습 데이터 창(FW-08)의 내보내기 탭이 쓰는 값입니다. 가린 것의 종류는 부호로만 보내고,
화면에 보일 문구는 웹이 고릅니다. 가린 부분의 원래 글은 응답에 담지 않습니다.
묶음의 목록(TR-01)도 여기에 둡니다.
"""

import uuid
from datetime import datetime
from typing import Annotated, Self

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from shared.domain.datasets import DatasetExportStatus, DatasetExportStep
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


class ExportFileView(_Schema):
    """
    묶음에 든 파일 하나.

    @param name: 파일 이름
    @param size_bytes: 크기(바이트)
    @param sha256: 파일의 체크섬
    """

    name: str
    size_bytes: int = Field(ge=0)
    sha256: str


class DatasetExportView(_Schema):
    """
    학습 데이터 묶음 하나(TR-01).

    @param version: 묶음의 버전
    @param status: 상태(만드는 중, 준비됨, 실패)
    @param sample_count: 묶음에 든 표본의 수
    @param mask_count: 가린 곳의 수
    @param files: 파일의 목록
    @param total_bytes: 파일 크기의 합
    @param checksum: 묶음 전체의 체크섬. 다 만들기 전에는 None
    @param error_code: 실패한 까닭의 부호
    @param step: 만드는 중이면 지금의 단계
    @param progress: 만드는 중이면 진행 정도(0~1)
    @param folder: 묶음이 놓인 이 PC의 폴더. 보여 주기만 하고 식별자로 쓰지 않습니다.
    """

    id: uuid.UUID
    version: int = Field(ge=1)
    status: DatasetExportStatus
    sample_count: int = Field(ge=0)
    mask_count: int = Field(ge=0)
    files: list[ExportFileView]
    total_bytes: int = Field(ge=0)
    checksum: str | None
    error_code: str | None
    step: DatasetExportStep | None
    progress: float | None
    folder: str | None
    created_at: datetime
    finished_at: datetime | None


class DatasetExportListView(_Schema):
    """
    묶음의 목록.

    @param items: 묶음(새 버전부터)
    @param next_version: 다음에 만들 묶음이 받을 버전
    @param is_building: 만드는 중인 묶음이 있는지. 있으면 새로 만들 수 없습니다.
    """

    items: list[DatasetExportView]
    next_version: int = Field(ge=1)
    is_building: bool
