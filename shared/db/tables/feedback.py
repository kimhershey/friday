"""
@file feedback.py
@description DB(CMN-DB-02) — 묶음 "피드백과 학습 데이터"의 테이블 정의입니다(feedback_events).
@module shared.db.tables.feedback

피드백은 덧붙이기만 하고 고치지 않습니다. 평가를 바꾸면 새 줄을 더하고, 가장 나중의 줄이 지금의 평가입니다.
대화를 지우면 그 대화의 피드백도 함께 지워집니다(TR-13).
"""

import uuid
from datetime import datetime

from sqlalchemy import (
    BigInteger,
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Identity,
    Index,
    Integer,
    String,
    Text,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from shared.db.base import Base


class FeedbackEventRow(Base):
    """
    피드백 한 건.

    @param sequence: 남긴 순서. 같은 답에 남긴 것 가운데 이 값이 가장 큰 줄이 지금의 평가입니다.
    @param conversation_id: 평가한 답이 든 대화
    @param turn_index: 평가한 답의 턴
    @param message_id: 평가한 답(assistant 메시지)의 번호
    @param kind: 종류(평가, 고친 답, 거둠)
    @param score: 원래의 답에 매긴 점수(0에서 1). 거둔 줄은 None
    @param origin: 점수를 누가 매겼는지
    @param corrected_text: 고친 답. 고친 답이 아니면 None
    @param reason_tags: 이유 태그의 목록
    @param channel: 어디서 남겼는지(화면, 음성)
    @param needs_review: 외부 내용을 읽은 턴이라 표본으로 쓰기 전에 확인이 필요한지
    """

    __tablename__ = "feedback_events"
    __table_args__ = (
        Index("ix_feedback_events_conversation_id_turn_index", "conversation_id", "turn_index"),
        Index("ix_feedback_events_message_id_sequence", "message_id", "sequence"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    sequence: Mapped[int] = mapped_column(BigInteger, Identity(always=True), nullable=False)
    conversation_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("conversations.id", ondelete="CASCADE"), nullable=False
    )
    turn_index: Mapped[int] = mapped_column(Integer, nullable=False)
    message_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    kind: Mapped[str] = mapped_column(String(16), nullable=False)
    score: Mapped[float | None] = mapped_column(Float, nullable=True)
    origin: Mapped[str] = mapped_column(String(16), nullable=False)
    corrected_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    reason_tags: Mapped[list[str]] = mapped_column(JSONB, nullable=False, server_default="[]")
    channel: Mapped[str] = mapped_column(String(16), nullable=False)
    needs_review: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="false")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
