"""
@file feedback.py
@description DB(CMN-DB-02) — 묶음 "피드백과 학습 데이터"의 테이블 정의입니다(feedback_events, training_samples, dataset_exports, dataset_export_items).
@module shared.db.tables.feedback

피드백은 덧붙이기만 하고 고치지 않습니다. 평가를 바꾸면 새 줄을 더하고, 가장 나중의 줄이 지금의 평가입니다.
자동 점수(TR-10)도 같은 테이블에 출처만 달리해 덧붙입니다. 사용자가 남긴 줄이 있으면 그것이 우선합니다.
대화를 지우면 그 대화의 피드백과 표본도 함께 지워집니다(TR-13).
표본에는 글을 담지 않습니다. 질문과 답은 메시지에, 고친 답은 피드백에 있고 표본은 그것을 가리킵니다.
내보낸 묶음의 파일은 Data Storage에 두고, 여기에는 목록과 버전, 추출 기준, 표본 수, 체크섬만 적습니다(TR-01).
"""

import uuid
from datetime import datetime
from typing import Any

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
    @param corrected_tool_name: 고친 답과 함께 남긴 올바른 도구의 이름. 부르지 않았어야 하면 `none`, 남기지 않았으면 None
    @param corrected_tool_arguments: 그 도구에 넘겼어야 하는 인자. 남기지 않았으면 None
    @param reason_tags: 이유 태그의 목록
    @param channel: 어디서 남겼는지(화면, 음성)
    @param needs_review: 외부 내용을 읽은 턴이라 표본으로 쓰기 전에 확인이 필요한지
    @param signals: 자동 점수의 줄에만 적는, 턴에서 읽은 자동 신호의 목록(TR-10)
    @param judge_reason: 채점 모델이 점수와 함께 적은 이유. 채점 모델의 줄이 아니면 None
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
    corrected_tool_name: Mapped[str | None] = mapped_column(String(128), nullable=True)
    corrected_tool_arguments: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    reason_tags: Mapped[list[str]] = mapped_column(JSONB, nullable=False, server_default="[]")
    channel: Mapped[str] = mapped_column(String(16), nullable=False)
    needs_review: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="false")
    signals: Mapped[list[str]] = mapped_column(JSONB, nullable=False, server_default="[]")
    judge_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class TrainingSampleRow(Base):
    """
    학습 표본 하나. 평가나 고친 답, 자동 점수가 남은 답마다 하나씩 생깁니다(TR-11).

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


class DatasetExportRow(Base):
    """
    학습 데이터 묶음 하나(TR-01, TR-06). 파일은 Data Storage의 "exports/v<버전>/"에 있습니다.

    @param version: 묶음의 버전. 1부터 차례로 늘고, 지운 묶음의 번호를 다시 쓰지 않습니다.
    @param status: 상태(만드는 중, 준비됨, 실패)
    @param job_id: 이 묶음을 만드는 작업의 번호
    @param criteria: 추출 기준(점수의 문턱, 가린 종류 등)
    @param sample_count: 묶음에 든 표본의 수
    @param mask_count: 가린 곳의 수
    @param mask_counts: 종류별로 가린 곳의 수
    @param files: 파일의 목록(이름, 크기, sha256)
    @param checksum: 묶음 전체의 체크섬(파일별 sha256을 이름 순서로 이어 다시 sha256)
    @param error_code: 실패한 까닭의 부호
    """

    __tablename__ = "dataset_exports"
    __table_args__ = (UniqueConstraint("version"),)

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    version: Mapped[int] = mapped_column(Integer, Identity(always=True), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    job_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    criteria: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, server_default="{}")
    sample_count: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    mask_count: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    mask_counts: Mapped[dict[str, int]] = mapped_column(JSONB, nullable=False, server_default="{}")
    files: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, nullable=False, server_default="[]")
    checksum: Mapped[str | None] = mapped_column(String(64), nullable=True)
    error_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class DatasetExportItemRow(Base):
    """
    묶음에 든 표본 하나. 어느 표본이 어느 버전에 들어갔는지 남깁니다.

    표본이나 대화를 나중에 지워도 이 줄은 남습니다. 이미 만든 묶음의 파일에는 그 글이 들어 있기 때문입니다.

    @param export_id: 묶음
    @param sample_id: 표본의 번호
    @param message_id: 답(assistant 메시지)의 번호
    @param pair_hash: 가린 뒤의 질문과 답의 해시
    @param mask_count: 이 표본에서 가린 곳의 수
    """

    __tablename__ = "dataset_export_items"
    __table_args__ = (Index("ix_dataset_export_items_export_id", "export_id"),)

    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    export_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("dataset_exports.id", ondelete="CASCADE"), nullable=False
    )
    sample_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    message_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    pair_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    mask_count: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
