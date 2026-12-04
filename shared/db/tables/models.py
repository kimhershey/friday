"""
@file models.py
@description DB(CMN-DB-02) — 묶음 "모델"의 테이블 정의입니다(models, model_profiles, slots, deployments, eval_runs).
@module shared.db.tables.models

등록부에는 메타데이터만 둡니다. 모델 파일은 Data Storage에 있고 여기에는 저장 키만 남깁니다(규칙 6).
"""

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    DateTime,
    ForeignKey,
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


class ModelRow(Base):
    """
    등록부의 모델 하나.

    @param kind: 종류(대화, 시각, 음성 인식, 음성 합성, 호출어, 임베딩, 외부 학습 어댑터)
    @param model_format: 파일 형식(GGUF, safetensors, ONNX)
    @param storage_key: Data Storage의 저장 키. 가져오는 중에는 비어 있습니다.
    @param origin_kind: 출처의 종류(주소, 로컬 파일, 외부 학습물)
    @param origin_ref: 출처(주소나 파일 이름)
    @param base_model: 외부 학습물일 때의 기반 모델(사람이 읽는 이름)
    @param base_model_id: 어댑터일 때, 함께 올리는 바탕 모델. 바탕 모델은 어댑터가 있는 동안 지우지 못합니다.
    @param dataset_version: 외부 학습물일 때 쓴 데이터 묶음의 버전
    @param capabilities: 지원 기능(입력 종류, 도구 호출, 추론 모드)
    @param measurements: 실측값(컨텍스트 길이별 GPU 메모리, 초당 토큰, 적재 시간)
    @param status: 상태(가져오는 중, 검증 중, 사용 가능, 실패, 보관)
    """

    __tablename__ = "models"
    __table_args__ = (
        UniqueConstraint("name", "version"),
        Index("ix_models_status", "status"),
        Index("ix_models_base_model_id", "base_model_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    version: Mapped[str] = mapped_column(String(100), nullable=False, server_default="")
    kind: Mapped[str] = mapped_column(String(32), nullable=False)
    model_format: Mapped[str] = mapped_column(String(32), nullable=False)
    quantization: Mapped[str | None] = mapped_column(String(32), nullable=True)
    storage_key: Mapped[str | None] = mapped_column(String(500), nullable=True)
    size_bytes: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    checksum_sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    license_name: Mapped[str | None] = mapped_column(String(200), nullable=True)
    license_commercial_use: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    license_shareable: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    origin_kind: Mapped[str] = mapped_column(String(32), nullable=False)
    origin_ref: Mapped[str] = mapped_column(Text, nullable=False)
    base_model: Mapped[str | None] = mapped_column(String(200), nullable=True)
    base_model_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("models.id", ondelete="RESTRICT"), nullable=True
    )
    dataset_version: Mapped[str | None] = mapped_column(String(100), nullable=True)
    capabilities: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, server_default="{}")
    measurements: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, server_default="{}")
    status: Mapped[str] = mapped_column(String(32), nullable=False)
    status_detail: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )


class ModelProfileRow(Base):
    """
    모델과 프로필의 연결. 프로필 자체는 저장소의 설정 파일이고 여기에는 이름만 둡니다.

    @param profile_id: 프로필 이름(`profiles/models/<이름>.toml`)
    """

    __tablename__ = "model_profiles"

    model_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("models.id", ondelete="CASCADE"), primary_key=True
    )
    profile_id: Mapped[str] = mapped_column(String(100), nullable=False)
    linked_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )


class SlotRow(Base):
    """
    자리 배정 하나. GPU 운영 모드마다 자리별로 한 줄입니다.

    @param operating_mode: GPU 운영 모드(normal, yield, minimal)
    @param name: 자리 이름(chat_main, chat_fast 등)
    @param model_id: 꽂힌 모델. 비어 있으면 이 모드에서 그 자리를 쓰지 않습니다.
    """

    __tablename__ = "slots"

    operating_mode: Mapped[str] = mapped_column(String(16), primary_key=True)
    name: Mapped[str] = mapped_column(String(32), primary_key=True)
    model_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("models.id", ondelete="SET NULL"), nullable=True
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )


class DeploymentRow(Base):
    """
    배치 기록 한 줄. 자리 배정을 바꿀 때마다 남겨, 한 번에 되돌릴 수 있게 합니다(TR-04).

    @param previous_model_id: 바꾸기 전에 꽂혀 있던 모델
    @param budget: 바꿀 때 계산한 GPU 메모리 합계와 예산
    """

    __tablename__ = "deployments"
    __table_args__ = (Index("ix_deployments_created_at", "created_at"),)

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    operating_mode: Mapped[str] = mapped_column(String(16), nullable=False)
    slot_name: Mapped[str] = mapped_column(String(32), nullable=False)
    model_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("models.id", ondelete="SET NULL"), nullable=True
    )
    previous_model_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("models.id", ondelete="SET NULL"), nullable=True
    )
    budget: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, server_default="{}")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class EvalRunRow(Base):
    """
    모델 평가 한 번(TR-04, NF-17). 가져온 모델과 학습에 쓴 묶음의 버전을 함께 적습니다.

    @param model_id: 평가한 모델
    @param status: 상태(돌리는 중, 끝남, 실패)
    @param job_id: 이 평가를 돌리는 작업의 번호
    @param profile_id: 평가할 때 쓴 모델 프로필
    @param spec_label: 평가할 때 쓴 실행 명세의 이름과 버전
    @param dataset_version: 모델을 학습할 때 쓴 묶음의 버전(등록부에 적힌 값의 사본)
    @param sets: 세트별 결과(세트 이름과 버전, 항목 수, 통과 수, 점수, 통과하지 못한 항목)
    @param total: 전체 항목 수
    @param passed: 통과한 항목 수
    @param error_code: 실패한 까닭의 부호
    """

    __tablename__ = "eval_runs"
    __table_args__ = (Index("ix_eval_runs_model_id_created_at", "model_id", "created_at"),)

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    model_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("models.id", ondelete="CASCADE"), nullable=False
    )
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    job_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    profile_id: Mapped[str | None] = mapped_column(String(100), nullable=True)
    spec_label: Mapped[str | None] = mapped_column(String(100), nullable=True)
    dataset_version: Mapped[str | None] = mapped_column(String(100), nullable=True)
    sets: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, nullable=False, server_default="[]")
    total: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    passed: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    error_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
