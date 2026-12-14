"""
@file memories.py
@description 기억(SVC-MEM) — 장기 기억 API의 요청과 응답 모양입니다.
@module backend.app.schemas.memories

화면의 기억 창(FW-02)이 쓰는 값입니다. 신뢰 구분과 출처는 부호로만 보내고, 화면에 보일 문구는 웹이 고릅니다.
"""

import uuid
from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from shared.domain.memories import (
    MAX_MEMORY_CHARACTERS,
    MEMORY_LIMIT_MAX,
    MEMORY_LIMIT_MIN,
    MemorySource,
    MemoryTrust,
)

_MemoryText = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=MAX_MEMORY_CHARACTERS),
]


class _Schema(BaseModel):
    """API 모양의 공통 설정."""

    model_config = ConfigDict(frozen=True, extra="forbid")


class MemoryView(_Schema):
    """
    기억 한 건.

    @param origin: 외부 자료에서 나온 기억이면 그 자료의 이름
    """

    id: uuid.UUID
    text: str
    source: MemorySource
    trust: MemoryTrust
    origin: str | None
    created_at: datetime
    updated_at: datetime


class MemoryList(_Schema):
    """
    기억 목록과 건수.

    @param items: 조건에 맞는 기억(새로 넣은 것부터)
    @param total: 저장된 기억의 전체 건수
    @param pending: 확인을 기다리는(신뢰 안 함) 기억의 건수
    @param max_count: 넣을 수 있는 최대 건수
    """

    items: list[MemoryView]
    total: int
    pending: int
    max_count: int


class MemoryCreateBody(_Schema):
    """사용자가 직접 넣는 기억."""

    text: _MemoryText


class MemoryUpdateBody(_Schema):
    """
    기억을 고치는 요청.

    @param text: 새 글. 고치면 사용자가 확인한 기억이 됩니다.
    @param trust: 확인을 기다리던 기억을 쓰기로 할 때 "trusted"
    """

    text: _MemoryText | None = None
    trust: Literal[MemoryTrust.TRUSTED] | None = None


class MemorySettingsView(_Schema):
    """
    기억 설정.

    @param auto_save: 대화에서 자동으로 기억하는지
    @param auto_use: 기억을 대답에 쓰는지
    @param max_count: 넣을 수 있는 최대 건수
    """

    auto_save: bool
    auto_use: bool
    max_count: int


class MemorySettingsBody(_Schema):
    """
    기억 설정을 바꾸는 요청. 적은 항목만 바꿉니다.

    @param max_count: 넣을 수 있는 최대 건수. 지금 건수보다 낮추면 넘는 기억을 오래된 것부터 바로 버립니다.
    """

    auto_save: bool | None = None
    auto_use: bool | None = None
    max_count: Annotated[int, Field(ge=MEMORY_LIMIT_MIN, le=MEMORY_LIMIT_MAX)] | None = None
