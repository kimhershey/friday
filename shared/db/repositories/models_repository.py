"""
@file models_repository.py
@description DB(CMN-DB-09) — 모델 저장소. models, model_profiles, slots, deployments에 닿는 코드는 여기에만 둡니다.
@module shared.db.repositories.models_repository

백엔드(등록, 자리 배정)와 작업 실행기(가져오기, 추론 서버 띄우기)가 함께 씁니다.
"""

import uuid
from collections.abc import Collection, Sequence
from dataclasses import dataclass
from typing import Any

from sqlalchemy import delete, func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from shared.db.tables.models import DeploymentRow, ModelProfileRow, ModelRow, SlotRow
from shared.domain.models import ModelFormat, ModelKind, ModelStatus, is_chat_servable
from shared.domain.operating_mode import OperatingMode


@dataclass(frozen=True)
class SlotAssignment:
    """
    자리 하나의 배정.

    @param slot_name: 자리 이름
    @param model: 꽂힌 모델. 비어 있으면 None
    @param profile_id: 모델에 연결된 프로필의 이름. 연결이 없으면 None
    """

    slot_name: str
    model: ModelRow | None
    profile_id: str | None


def can_serve_chat(row: ModelRow) -> bool:
    """
    대화 추론 서버에 올릴 수 있는 모델인지 봅니다(GGUF 대화 모델, 바탕 모델이 정해진 GGUF 어댑터).

    @param row: 등록부의 모델
    """
    return is_chat_servable(
        ModelKind(row.kind), ModelFormat(row.model_format), has_base=row.base_model_id is not None
    )


def is_usable_base(row: ModelRow) -> bool:
    """
    어댑터를 얹을 수 있는 바탕 모델인지 봅니다(사용 가능한 GGUF 대화 모델).

    @param row: 등록부의 모델
    """
    is_gguf_chat = row.kind == ModelKind.CHAT.value and row.model_format == ModelFormat.GGUF.value
    return is_gguf_chat and row.status == ModelStatus.AVAILABLE.value


class ModelsRepository:
    """모델 등록부, 프로필 연결, 자리 배정, 배치 기록의 읽기와 쓰기."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def add(self, model: ModelRow) -> ModelRow:
        """
        등록부에 모델을 더합니다.

        @param model: 채워 둔 모델 줄
        @returns DB가 채운 값(번호, 시각)이 든 같은 줄
        """
        self._session.add(model)
        await self._session.flush()
        await self._session.refresh(model)
        return model

    async def get(self, model_id: uuid.UUID) -> ModelRow | None:
        """모델 하나를 읽습니다."""
        return await self._session.get(ModelRow, model_id)

    async def get_many(self, model_ids: Collection[uuid.UUID]) -> dict[uuid.UUID, ModelRow]:
        """
        여러 모델을 한 번에 읽습니다.

        @param model_ids: 모델 번호들
        @returns 모델 번호와 모델. 없는 번호는 빠져 있습니다.
        """
        if not model_ids:
            return {}
        statement = select(ModelRow).where(ModelRow.id.in_(model_ids))
        rows = (await self._session.execute(statement)).scalars().all()
        return {row.id: row for row in rows}

    async def list_adapters_of(self, base_model_id: uuid.UUID) -> Sequence[ModelRow]:
        """
        이 모델을 바탕 모델로 쓰는 어댑터를 이름순으로 내줍니다.

        @param base_model_id: 바탕 모델의 번호
        """
        statement = (
            select(ModelRow)
            .where(ModelRow.base_model_id == base_model_id)
            .order_by(ModelRow.name, ModelRow.version)
        )
        return (await self._session.execute(statement)).scalars().all()

    async def find_by_name(self, name: str, version: str) -> ModelRow | None:
        """이름과 버전으로 모델을 찾습니다."""
        statement = select(ModelRow).where(ModelRow.name == name, ModelRow.version == version)
        return (await self._session.execute(statement)).scalar_one_or_none()

    async def list_all(self) -> Sequence[ModelRow]:
        """등록부의 모델을 새로 등록한 것부터 내줍니다."""
        statement = select(ModelRow).order_by(ModelRow.created_at.desc(), ModelRow.name)
        return (await self._session.execute(statement)).scalars().all()

    async def update_fields(self, model_id: uuid.UUID, **fields: Any) -> None:
        """
        모델의 일부 값을 고칩니다.

        @param model_id: 모델 번호
        @param fields: 고칠 열과 값
        """
        await self._session.execute(
            update(ModelRow).where(ModelRow.id == model_id).values(**fields)
        )

    async def set_status(
        self, model_id: uuid.UUID, status: ModelStatus, detail: str | None = None
    ) -> None:
        """모델의 상태를 바꿉니다."""
        await self.update_fields(model_id, status=status.value, status_detail=detail)

    async def delete(self, model_id: uuid.UUID) -> bool:
        """
        등록부에서 모델을 지웁니다. 파일은 부르는 쪽이 Data Storage에서 따로 지웁니다.

        @returns 지운 것이 있으면 True
        """
        result = await self._session.execute(
            delete(ModelRow).where(ModelRow.id == model_id).returning(ModelRow.id)
        )
        return result.scalar_one_or_none() is not None

    async def link_profile(self, model_id: uuid.UUID, profile_id: str) -> None:
        """모델에 프로필을 연결합니다. 이미 있으면 바꿉니다."""
        statement = insert(ModelProfileRow).values(model_id=model_id, profile_id=profile_id)
        statement = statement.on_conflict_do_update(
            index_elements=[ModelProfileRow.model_id],
            set_={"profile_id": statement.excluded.profile_id},
        )
        await self._session.execute(statement)

    async def get_profile_ids(self, model_ids: Sequence[uuid.UUID]) -> dict[uuid.UUID, str]:
        """여러 모델에 연결된 프로필의 이름을 한 번에 읽습니다."""
        if not model_ids:
            return {}
        statement = select(ModelProfileRow.model_id, ModelProfileRow.profile_id).where(
            ModelProfileRow.model_id.in_(model_ids)
        )
        result = await self._session.execute(statement)
        return {row.model_id: row.profile_id for row in result}

    async def list_slots(self, mode: OperatingMode) -> list[SlotAssignment]:
        """
        운영 모드 하나의 자리 배정을 모두 읽습니다. 한 번도 배정하지 않은 자리는 들어 있지 않습니다.

        @param mode: GPU 운영 모드
        """
        statement = (
            select(SlotRow.name, ModelRow, ModelProfileRow.profile_id)
            .outerjoin(ModelRow, SlotRow.model_id == ModelRow.id)
            .outerjoin(ModelProfileRow, ModelProfileRow.model_id == ModelRow.id)
            .where(SlotRow.operating_mode == mode.value)
            .order_by(SlotRow.name)
        )
        result = await self._session.execute(statement)
        return [
            SlotAssignment(slot_name=name, model=model, profile_id=profile_id)
            for name, model, profile_id in result
        ]

    async def get_slot(self, mode: OperatingMode, slot_name: str) -> SlotAssignment:
        """
        자리 하나의 배정을 읽습니다.

        @returns 배정. 한 번도 배정하지 않았으면 모델이 빈 배정
        """
        for assignment in await self.list_slots(mode):
            if assignment.slot_name == slot_name:
                return assignment
        return SlotAssignment(slot_name=slot_name, model=None, profile_id=None)

    async def assign_slot(
        self,
        mode: OperatingMode,
        slot_name: str,
        model_id: uuid.UUID | None,
        *,
        budget: dict[str, Any],
    ) -> DeploymentRow:
        """
        자리에 모델을 꽂거나 비우고, 배치 기록을 남깁니다.

        @param model_id: 꽂을 모델. None이면 자리를 비웁니다.
        @param budget: 배정할 때 계산한 GPU 메모리 합계와 예산
        @returns 남긴 배치 기록
        """
        previous = await self.get_slot(mode, slot_name)
        previous_model_id = previous.model.id if previous.model is not None else None

        statement = insert(SlotRow).values(
            operating_mode=mode.value, name=slot_name, model_id=model_id
        )
        statement = statement.on_conflict_do_update(
            index_elements=[SlotRow.operating_mode, SlotRow.name],
            set_={"model_id": statement.excluded.model_id},
        )
        await self._session.execute(statement)

        deployment = DeploymentRow(
            operating_mode=mode.value,
            slot_name=slot_name,
            model_id=model_id,
            previous_model_id=previous_model_id,
            budget=budget,
        )
        self._session.add(deployment)
        await self._session.flush()
        return deployment

    async def find_slot_usage(self) -> dict[uuid.UUID, list[tuple[str, str]]]:
        """
        모델이 꽂혀 있는 자리를 모델별로 모읍니다.

        @returns 모델 번호와 (운영 모드, 자리 이름)의 목록. 어디에도 꽂히지 않은 모델은 빠져 있습니다.
        """
        statement = (
            select(SlotRow.model_id, SlotRow.operating_mode, SlotRow.name)
            .where(SlotRow.model_id.is_not(None))
            .order_by(SlotRow.operating_mode, SlotRow.name)
        )
        usage: dict[uuid.UUID, list[tuple[str, str]]] = {}
        for model_id, operating_mode, name in await self._session.execute(statement):
            if model_id is not None:
                usage.setdefault(model_id, []).append((operating_mode, name))
        return usage

    async def latest_deployments(self, slot_name: str) -> Sequence[DeploymentRow]:
        """
        자리 하나를 가장 나중에 바꾼 배치 기록을 읽습니다. 한 번에 여러 운영 모드를 바꿨으면
        그 기록들이 함께 나옵니다(한 트랜잭션에서 남긴 기록은 시각이 같습니다).

        @param slot_name: 자리 이름
        @returns 가장 나중에 함께 남긴 배치 기록. 바꾼 적이 없으면 빈 목록
        """
        latest_at = (
            select(func.max(DeploymentRow.created_at))
            .where(DeploymentRow.slot_name == slot_name)
            .scalar_subquery()
        )
        statement = (
            select(DeploymentRow)
            .where(DeploymentRow.slot_name == slot_name, DeploymentRow.created_at == latest_at)
            .order_by(DeploymentRow.operating_mode)
        )
        return (await self._session.execute(statement)).scalars().all()

    async def list_deployments(self, limit: int = 20) -> Sequence[DeploymentRow]:
        """배치 기록을 새것부터 내줍니다."""
        statement = select(DeploymentRow).order_by(DeploymentRow.created_at.desc()).limit(limit)
        return (await self._session.execute(statement)).scalars().all()
