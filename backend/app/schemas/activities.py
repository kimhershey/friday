"""
@file activities.py
@description 활동 기록(SVC-TOOL-06) — 활동 기록 API의 응답 모양입니다. 읽기만 있습니다.
@module backend.app.schemas.activities

화면의 활동 기록 창(FW-05)과 최근 수행 판이 쓰는 값입니다. 인자의 비밀 값은 가려져 있습니다.
"""

import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict

from shared.domain.tools import (
    ApprovalStatus,
    DecisionChannel,
    ExecutionLocation,
    ExecutionOutcome,
    RequestChannel,
)


class _Schema(BaseModel):
    """API 모양의 공통 설정."""

    model_config = ConfigDict(frozen=True, extra="forbid")


class ActivityView(_Schema):
    """
    활동 기록 한 건.

    @param turn_id: 호출한 턴의 번호
    @param conversation_id: 호출한 대화의 번호. 대화가 지워졌어도 번호는 남습니다.
    @param title: 한 일을 한 줄로 적은 이름
    @param arguments: 모델이 넘긴 인자(비밀 값은 가림)
    @param base_grade: 도구의 기본 등급
    @param grade: 판정한 등급
    @param grade_reasons: 기본 등급에서 올린 까닭들
    @param approval_status: 승인 요청이 어떻게 끝났는지. 승인이 필요 없었으면 None
    @param approval_channel: 승인이나 거부를 받은 길
    @param outcome: 어떻게 끝났는지
    @param duration_ms: 실행에 걸린 시간. 실행하지 않았으면 None
    """

    id: uuid.UUID
    turn_id: str | None
    conversation_id: uuid.UUID | None
    tool_name: str
    title: str
    target: str | None
    detail: str | None
    arguments: dict[str, Any]
    location: ExecutionLocation
    base_grade: int
    grade: int
    grade_reasons: list[str]
    request_channel: RequestChannel
    request_text: str | None
    approval_status: ApprovalStatus | None
    approval_channel: DecisionChannel | None
    outcome: ExecutionOutcome
    result_summary: str | None
    duration_ms: int | None
    created_at: datetime


class ActivityList(_Schema):
    """
    활동 기록의 목록.

    @param items: 조건에 맞는 기록(새것부터)
    @param total: 조건에 맞는 기록의 전체 건수
    """

    items: list[ActivityView]
    total: int
