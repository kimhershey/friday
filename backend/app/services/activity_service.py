"""
@file activity_service.py
@description service 계층(SVC-TOOL-06) — 도구 게이트웨이를 거친 호출을 활동 기록으로 남기고 읽어 줍니다.
@module backend.app.services.activity_service

기록은 넣기만 합니다. 고치거나 지우는 기능은 없습니다.
"""

import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from fastapi import status

from backend.app.core.errors import ApiError
from backend.app.repositories.tool_execution_repository import (
    ActivityFilter,
    ToolExecutionRepository,
)
from backend.app.schemas.activities import ActivityList, ActivityView
from shared.db.engine import SessionFactory, session_scope
from shared.db.tables.tools import ToolExecutionRow
from shared.domain.tools import (
    MAX_ACTION_TITLE_CHARACTERS,
    ApprovalStatus,
    DecisionChannel,
    ExecutionLocation,
    ExecutionOutcome,
    PermissionGrade,
    RequestChannel,
)

# 결과 요약의 최대 글자 수. 긴 결과는 앞부분만 남깁니다.
_MAX_SUMMARY_CHARACTERS = 500


@dataclass(frozen=True)
class ActivityRecord:
    """
    남길 활동 한 건.

    @param arguments: 비밀 값을 가린 인자
    @param grade_reasons: 기본 등급에서 올린 까닭들
    @param approval_id: 승인을 물었으면 그 요청의 번호
    @param approval_status: 승인 요청이 어떻게 끝났는지
    @param approval_channel: 승인이나 거부를 받은 길
    @param duration_ms: 실행에 걸린 시간. 실행하지 않았으면 None
    """

    turn_id: str
    conversation_id: uuid.UUID | None
    tool_name: str
    title: str
    target: str | None
    detail: str | None
    arguments: dict[str, Any]
    location: ExecutionLocation
    base_grade: PermissionGrade
    grade: PermissionGrade
    request_channel: RequestChannel
    request_text: str | None
    outcome: ExecutionOutcome
    grade_reasons: tuple[str, ...] = ()
    approval_id: uuid.UUID | None = None
    approval_status: ApprovalStatus | None = None
    approval_channel: DecisionChannel | None = None
    result_summary: str | None = None
    duration_ms: int | None = None


@dataclass(frozen=True)
class ActivityQuery:
    """
    활동 기록을 거르는 조건. 비운 항목은 거르지 않습니다.

    @param outcomes: 이 결과들만
    @param approval_statuses: 승인이 이렇게 끝난 것만
    @param grades: 이 등급들만
    @param text: 이름, 대상, 사용자의 말에 이 글이 들어 있는 것만
    @param since: 이 시각부터
    @param until: 이 시각 전까지
    """

    outcomes: Sequence[ExecutionOutcome] = ()
    approval_statuses: Sequence[ApprovalStatus] = ()
    grades: Sequence[PermissionGrade] = ()
    text: str | None = None
    since: datetime | None = None
    until: datetime | None = None


def _clip(text: str, limit: int) -> str:
    """글을 정한 길이로 자릅니다."""
    if len(text) <= limit:
        return text
    return f"{text[: limit - 1]}…"


def _view(row: ToolExecutionRow) -> ActivityView:
    """DB의 기록을 API 모양으로 바꿉니다."""
    approval_status = ApprovalStatus(row.approval_status) if row.approval_status else None
    approval_channel = DecisionChannel(row.approval_channel) if row.approval_channel else None
    return ActivityView(
        id=row.id,
        turn_id=row.turn_id,
        conversation_id=row.conversation_id,
        tool_name=row.tool_name,
        title=row.title,
        target=row.target,
        detail=row.detail,
        arguments=row.arguments,
        location=ExecutionLocation(row.location),
        base_grade=row.base_grade,
        grade=row.grade,
        grade_reasons=list(row.grade_reasons),
        request_channel=RequestChannel(row.request_channel),
        request_text=row.request_text,
        approval_status=approval_status,
        approval_channel=approval_channel,
        outcome=ExecutionOutcome(row.outcome),
        result_summary=row.result_summary,
        duration_ms=row.duration_ms,
        created_at=row.created_at,
    )


class ActivityService:
    """
    활동 기록 서비스.

    @param session_factory: DB 세션을 만드는 공장
    """

    def __init__(self, *, session_factory: SessionFactory) -> None:
        self._session_factory = session_factory

    async def record(self, record: ActivityRecord) -> uuid.UUID:
        """
        활동 한 건을 남깁니다.

        @param record: 남길 활동
        @returns: 기록의 번호
        """
        row = ToolExecutionRow(
            turn_id=record.turn_id,
            conversation_id=record.conversation_id,
            tool_name=record.tool_name,
            title=_clip(record.title, MAX_ACTION_TITLE_CHARACTERS),
            target=record.target,
            detail=record.detail,
            arguments=record.arguments,
            location=record.location.value,
            base_grade=int(record.base_grade),
            grade=int(record.grade),
            grade_reasons=list(record.grade_reasons),
            request_channel=record.request_channel.value,
            request_text=record.request_text,
            approval_id=record.approval_id,
            approval_status=_value(record.approval_status),
            approval_channel=_value(record.approval_channel),
            outcome=record.outcome.value,
            result_summary=_clip_optional(record.result_summary, _MAX_SUMMARY_CHARACTERS),
            duration_ms=record.duration_ms,
        )
        async with session_scope(self._session_factory) as session:
            saved = await ToolExecutionRepository(session).add(row)
            return saved.id

    async def list_activities(
        self, query: ActivityQuery, *, limit: int, offset: int
    ) -> ActivityList:
        """
        조건에 맞는 기록을 새것부터 내줍니다.

        @param query: 거르는 조건
        @param limit: 최대 건수
        @param offset: 건너뛸 건수
        """
        criteria = ActivityFilter(
            outcomes=query.outcomes,
            approval_statuses=query.approval_statuses,
            grades=[int(grade) for grade in query.grades],
            query=query.text,
            since=query.since,
            until=query.until,
        )
        async with session_scope(self._session_factory) as session:
            repository = ToolExecutionRepository(session)
            rows = await repository.list_rows(criteria, limit=limit, offset=offset)
            total = await repository.count(criteria)
            return ActivityList(items=[_view(row) for row in rows], total=total)

    async def get_activity(self, activity_id: uuid.UUID) -> ActivityView:
        """
        기록 한 건을 읽습니다.

        @raises ApiError 없는 기록일 때(404)
        """
        async with session_scope(self._session_factory) as session:
            row = await ToolExecutionRepository(session).get(activity_id)
            if row is None:
                raise ApiError(
                    status.HTTP_404_NOT_FOUND, "activity_not_found", "활동 기록이 없습니다"
                )
            return _view(row)


def _clip_optional(text: str | None, limit: int) -> str | None:
    """글이 있으면 정한 길이로 자릅니다."""
    return _clip(text, limit) if text is not None else None


def _value(member: ApprovalStatus | DecisionChannel | None) -> str | None:
    """낱말의 값을 꺼냅니다. 없으면 None"""
    return member.value if member is not None else None
