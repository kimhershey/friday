"""
@file conversations.py
@description DB(CMN-DB-02) — 묶음 "대화"의 테이블 정의입니다(conversations, messages, turn_traces, memories).
@module shared.db.tables.conversations

메시지는 하네스의 표준 메시지를 JSON 그대로 담습니다. 화면 목록과 검색에 쓰는 값(역할, 출처,
블록을 뺀 글)만 따로 열로 둡니다. 장기 기억(memories)도 이 묶음에 있습니다.
"""

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    Boolean,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from shared.db.base import Base


class ConversationRow(Base):
    """
    대화 하나.

    @param title: 화면 목록에 보이는 제목. 첫 말에서 만듭니다.
    @param next_turn_index: 다음 턴이 받을 번호
    @param summary: 컨텍스트에서 밀려난 앞부분의 요약. 아직 접은 턴이 없으면 None
    @param summarized_turns: 요약에 들어간 턴의 수. 이 번호보다 앞의 턴은 모델에 다시 보내지 않습니다.
    @param recorded: 학습 데이터로 모아도 되는 대화인지. False면 기록하지 않는 대화입니다(TR-13).
    """

    __tablename__ = "conversations"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    title: Mapped[str | None] = mapped_column(String(200), nullable=True)
    next_turn_index: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    summarized_turns: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    recorded: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="true")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )


class MessageRow(Base):
    """
    대화의 메시지 하나.

    @param position: 대화 안에서의 순서(0부터)
    @param turn_index: 몇 번째 턴의 메시지인지
    @param source: 출처. 음성과 화면 입력을 가릅니다.
    @param plain_text: 블록을 뺀 글(사용자의 말이나 모델의 답)
    @param content: 표준 메시지 전체
    """

    __tablename__ = "messages"
    __table_args__ = (
        UniqueConstraint("conversation_id", "position"),
        Index("ix_messages_conversation_id_turn_index", "conversation_id", "turn_index"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    conversation_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("conversations.id", ondelete="CASCADE"), nullable=False
    )
    position: Mapped[int] = mapped_column(Integer, nullable=False)
    turn_index: Mapped[int] = mapped_column(Integer, nullable=False)
    role: Mapped[str] = mapped_column(String(16), nullable=False)
    source: Mapped[str] = mapped_column(String(32), nullable=False)
    trust: Mapped[str] = mapped_column(String(16), nullable=False)
    plain_text: Mapped[str] = mapped_column(Text, nullable=False)
    content: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class TurnTraceRow(Base):
    """
    턴 하나의 실행 기록. 수치와 분류만 담고 대화의 글은 담지 않습니다.

    @param trace: 하네스의 실행 기록 전체
    @param turn_index: 대화 안에서의 턴 번호. 피드백과 짝을 맞출 때 씁니다.
    @param input_key: 모델에 넣은 입력의 전문을 둔 Data Storage의 저장 키. 남기지 않았거나 보관 기한이 지나 지웠으면 None
    """

    __tablename__ = "turn_traces"
    __table_args__ = (Index("ix_turn_traces_conversation_id", "conversation_id"),)

    turn_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    conversation_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("conversations.id", ondelete="SET NULL"), nullable=True
    )
    slot: Mapped[str] = mapped_column(String(32), nullable=False)
    spec_label: Mapped[str] = mapped_column(String(200), nullable=False)
    profile_id: Mapped[str] = mapped_column(String(100), nullable=False)
    mode: Mapped[str] = mapped_column(String(32), nullable=False)
    outcome: Mapped[str] = mapped_column(String(32), nullable=False)
    stop_reason: Mapped[str | None] = mapped_column(String(32), nullable=True)
    duration_ms: Mapped[int] = mapped_column(Integer, nullable=False)
    trace: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    turn_index: Mapped[int | None] = mapped_column(Integer, nullable=True)
    input_key: Mapped[str | None] = mapped_column(String(300), nullable=True)


class MemoryRow(Base):
    """
    장기 기억 한 건. 대화가 바뀌어도 남는, 사용자에 대한 짧은 사실입니다.

    @param text: 기억의 글
    @param source: 출처(대화에서 자동으로 뽑음, 사용자가 직접 넣음)
    @param trust: 신뢰 구분. 신뢰 안 함은 사용자가 확인하기 전까지 대답에 쓰지 않습니다.
    @param origin: 외부 자료에서 나온 기억이면 그 자료의 이름(웹 페이지, 문서 등)
    @param conversation_id: 이 기억이 나온 대화. 대화를 지워도 기억은 남습니다.
    """

    __tablename__ = "memories"
    __table_args__ = (
        # 대소문자만 다른 같은 글은 한 건으로 봅니다.
        Index("uq_memories_text_lower", func.lower(text("text")), unique=True),
        Index("ix_memories_created_at", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    text: Mapped[str] = mapped_column(Text, nullable=False)
    source: Mapped[str] = mapped_column(String(16), nullable=False)
    trust: Mapped[str] = mapped_column(String(16), nullable=False)
    origin: Mapped[str | None] = mapped_column(String(200), nullable=True)
    conversation_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("conversations.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )
