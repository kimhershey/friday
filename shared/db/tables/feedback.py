"""
@file feedback.py
@description DB(CMN-DB-02) — 묶음 "피드백과 학습 데이터"의 테이블 정의입니다(feedback_events, training_samples).
@module shared.db.tables.feedback

피드백은 덧붙이기만 하고 고치지 않습니다. 평가를 바꾸면 새 줄을 더하고, 가장 나중의 줄이 지금의 평가입니다.
대화를 지우면 그 대화의 피드백과 표본도 함께 지워집니다(TR-13).
표본에는 글을 담지 않습니다. 질문과 답은 메시지에, 고친 답은 피드백에 있고 표본은 그것을 가리킵니다.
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
    UniqueConstraint,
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


class TrainingSampleRow(Base):
    """
    학습 표본 하나. 평가나 고친 답이 남은 답마다 하나씩 생깁니다(TR-11).

    @param conversation_id: 답이 든 대화
    @param turn_index: 답의 턴
    @param message_id: 답(assistant 메시지)의 번호. 답 하나에 표본은 하나입니다.
    @param status: 상태(후보, 확정, 제외, 평가 문항)
    @param decided_by: 상태를 누가 정했는지(규칙, 사용자)
    @param score: 표본의 점수. 고친 답이 있으면 1.0, 아니면 답에 매긴 점수
    @param has_correction: 고친 답이 있는지. 있으면 표본의 답은 고친 글입니다.
    @param needs_review: 밖에서 읽은 글이 든 턴이라 사용자의 확인 없이는 확정하지 않는지
    @param exclusion_reason: 제외한 까닭. 제외하지 않았으면 None
    @param pair_hash: 질문과 답의 해시. 같은 쌍을 한 번만 넣을 때 씁니다.
    """

    __tablename__ = "training_samples"
    __table_args__ = (
        UniqueConstraint("message_id"),
        Index("ix_training_samples_status_updated_at", "status", "updated_at"),
        Index("ix_training_samples_pair_hash", "pair_hash"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    conversation_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("conversations.id", ondelete="CASCADE"), nullable=False
    )
    turn_index: Mapped[int] = mapped_column(Integer, nullable=False)
    message_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    decided_by: Mapped[str] = mapped_column(String(8), nullable=False)
    score: Mapped[float] = mapped_column(Float, nullable=False)
    has_correction: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="false")
    needs_review: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="false")
    exclusion_reason: Mapped[str | None] = mapped_column(String(16), nullable=True)
    pair_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )
