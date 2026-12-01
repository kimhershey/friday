"""
@file tools.py
@description DB(CMN-DB-02) — 묶음 "도구와 승인"의 테이블 정의입니다(approvals, tool_executions).
@module shared.db.tables.tools

승인 요청(approvals)은 2·3등급 동작을 수행하기 전에 사용자에게 물은 기록이고,
활동 기록(tool_executions)은 도구 게이트웨이를 거친 모든 호출의 기록입니다.
활동 기록은 넣기만 하고 고치거나 지우지 않습니다. 인자의 비밀 값은 가려서 남깁니다.
대화는 다른 묶음이라 번호만 적고 외래 키는 두지 않습니다(PRE-07). 대화를 지워도 기록은 남습니다.
MCP 서버와 도구별 설정(mcp_servers, mcp_tools, tools)은 MCP 연동에서 이 묶음에 더합니다.
"""

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import DateTime, ForeignKey, Index, Integer, String, Text, func
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from shared.db.base import Base
from shared.domain.tools import MAX_ACTION_TITLE_CHARACTERS, MAX_TOOL_NAME_CHARACTERS


class ApprovalRow(Base):
    """
    승인 요청 하나.

    @param turn_id: 요청한 턴의 번호
    @param conversation_id: 요청한 대화의 번호
    @param title: 무엇을 하려는지 한 줄로 적은 이름
    @param target: 대상
    @param impact: 수행하면 생기는 영향
    @param detail: 그대로 보여 줄 내용(셸 명령 등)
    @param grade: 판정한 등급(2 또는 3)
    @param grade_reason: 기본 등급에서 올렸으면 그 까닭
    @param request_channel: 요청한 길(음성, 화면 등)
    @param request_text: 사용자가 한 말
    @param status: 상태(pending, approved, denied, timed_out, cancelled)
    @param decided_via: 승인이나 거부를 받은 길(voice, screen)
    @param expires_at: 이 시각까지 대답이 없으면 취소합니다.
    """

    __tablename__ = "approvals"
    __table_args__ = (Index("ix_approvals_status_created_at", "status", "created_at"),)

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    turn_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    conversation_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    tool_name: Mapped[str] = mapped_column(String(MAX_TOOL_NAME_CHARACTERS), nullable=False)
    title: Mapped[str] = mapped_column(String(MAX_ACTION_TITLE_CHARACTERS), nullable=False)
    target: Mapped[str | None] = mapped_column(Text, nullable=True)
    impact: Mapped[str | None] = mapped_column(Text, nullable=True)
    detail: Mapped[str | None] = mapped_column(Text, nullable=True)
    grade: Mapped[int] = mapped_column(Integer, nullable=False)
    grade_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    request_channel: Mapped[str] = mapped_column(String(16), nullable=False)
    request_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    decided_via: Mapped[str | None] = mapped_column(String(16), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class ToolExecutionRow(Base):
    """
    활동 기록 한 건. 도구 게이트웨이를 거친 호출 하나입니다.

    @param arguments: 모델이 넘긴 인자. 비밀 값은 가린 뒤에 담습니다.
    @param location: 도구가 도는 곳
    @param base_grade: 도구의 기본 등급
    @param grade: 인자와 상황을 보고 판정한 등급
    @param grade_reasons: 기본 등급에서 올린 까닭들
    @param approval_id: 승인을 받았으면 그 요청의 번호
    @param approval_status: 승인 요청이 어떻게 끝났는지. 승인이 필요 없었으면 None
    @param approval_channel: 승인이나 거부를 받은 길
    @param outcome: 어떻게 끝났는지(succeeded, failed, denied, refused 등)
    @param result_summary: 결과를 짧게 적은 글
    @param duration_ms: 실행에 걸린 시간. 실행하지 않았으면 None
    """

    __tablename__ = "tool_executions"
    __table_args__ = (Index("ix_tool_executions_created_at", "created_at"),)

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    turn_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    conversation_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    tool_name: Mapped[str] = mapped_column(String(MAX_TOOL_NAME_CHARACTERS), nullable=False)
    title: Mapped[str] = mapped_column(String(MAX_ACTION_TITLE_CHARACTERS), nullable=False)
    target: Mapped[str | None] = mapped_column(Text, nullable=True)
    detail: Mapped[str | None] = mapped_column(Text, nullable=True)
    arguments: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, server_default="{}")
    location: Mapped[str] = mapped_column(String(16), nullable=False)
    base_grade: Mapped[int] = mapped_column(Integer, nullable=False)
    grade: Mapped[int] = mapped_column(Integer, nullable=False)
    grade_reasons: Mapped[list[str]] = mapped_column(JSONB, nullable=False, server_default="[]")
    request_channel: Mapped[str] = mapped_column(String(16), nullable=False)
    request_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    approval_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("approvals.id", ondelete="SET NULL"), nullable=True
    )
    approval_status: Mapped[str | None] = mapped_column(String(16), nullable=True)
    approval_channel: Mapped[str | None] = mapped_column(String(16), nullable=True)
    outcome: Mapped[str] = mapped_column(String(24), nullable=False)
    result_summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    duration_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
