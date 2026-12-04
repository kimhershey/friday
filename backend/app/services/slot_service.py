"""
@file slot_service.py
@description 모델 관리(SVC-MODEL-03) — 자리에 모델을 배정하고 배치 기록을 남깁니다(EX-05).
@module backend.app.services.slot_service

서비스는 모델 이름이 아니라 자리 이름으로 추론을 요청합니다. 여기서는 운영 모드마다의 자리 배정
묶음을 저장하기 전에 GPU 메모리 예산 안에 드는지 셈하고, 넘으면 저장하지 않고 넘는 양을 알립니다.
모델을 실제로 올리고 내리는 일은 작업 실행기가 자리 테이블을 보고 맞춥니다(규칙 5).
"""

import logging
import uuid
from collections.abc import Mapping

from fastapi import status

from backend.app.core.errors import ApiError
from backend.app.schemas.models import (
    DeploymentList,
    DeploymentView,
    SlotAssignmentsBody,
    SlotBoard,
    SlotView,
)
from backend.app.services.model_service import to_budget_model
from shared.config.settings import GpuSettings
from shared.db.engine import SessionFactory, session_scope
from shared.db.repositories.models_repository import (
    ModelsRepository,
    can_serve_chat,
    is_usable_base,
)
from shared.db.tables.models import ModelRow
from shared.domain.gpu_budget import BudgetReport, calculate_budget
from shared.domain.models import (
    SLOT_DEFINITIONS,
    ModelKind,
    ModelStatus,
    fits_slot_kinds,
    get_slot_definition,
)
from shared.domain.operating_mode import OperatingMode

logger = logging.getLogger(__name__)

_Assignments = dict[str, ModelRow | None]


def _board(
    mode: OperatingMode,
    assignments: Mapping[str, ModelRow | None],
    report: BudgetReport,
    *,
    saved: bool,
) -> SlotBoard:
    """셈 결과와 배정을 화면용 자리판으로 바꿉니다."""
    rows_by_id = {str(row.id): row for row in assignments.values() if row is not None}
    slots: list[SlotView] = []
    for definition, load in zip(SLOT_DEFINITIONS, report.slots, strict=True):
        own = assignments.get(definition.name)
        effective = rows_by_id.get(load.model_id) if load.model_id is not None else None
        slots.append(
            SlotView(
                name=definition.name,
                kinds=list(definition.kinds),
                uses_gpu=definition.uses_gpu,
                shares_with=definition.shares_with,
                model_id=own.id if own is not None else None,
                model_name=own.name if own is not None else None,
                effective_model_id=effective.id if effective is not None else None,
                shared_from=load.shared_from,
                memory_mb=load.memory_mb,
                memory_is_estimated=load.is_estimated,
            )
        )
    return SlotBoard(
        operating_mode=mode,
        saved=saved,
        total_mb=report.total_mb,
        budget_mb=report.budget_mb,
        used_mb=report.used_mb,
        remaining_mb=report.remaining_mb,
        over_mb=report.over_mb,
        within_budget=report.is_within_budget,
        slots=slots,
    )


async def _adapter_is_ready(models: ModelsRepository, row: ModelRow) -> bool:
    """
    어댑터라면 바탕 모델과 함께 올릴 수 있는지 봅니다. 어댑터가 아니면 늘 True입니다.

    @param models: 모델 저장소
    @param row: 자리에 넣으려는 모델
    """
    if row.kind != ModelKind.ADAPTER.value:
        return True
    if not can_serve_chat(row) or row.base_model_id is None:
        return False
    base = await models.get(row.base_model_id)
    return base is not None and is_usable_base(base)


def _over_budget(report: BudgetReport, mode: OperatingMode | None = None) -> ApiError:
    """
    GPU 메모리 예산을 넘었다는 오류를 만듭니다. 넘는 양을 함께 보냅니다.

    @param report: 셈 결과
    @param mode: 여러 운영 모드를 함께 바꿀 때, 넘은 운영 모드
    """
    data: dict[str, int | str] = {
        "over_mb": report.over_mb,
        "used_mb": report.used_mb,
        "budget_mb": report.budget_mb,
    }
    if mode is not None:
        data["operating_mode"] = mode.value
    return ApiError(
        status.HTTP_409_CONFLICT,
        "gpu_budget_exceeded",
        "이 조합은 GPU 메모리 예산을 넘습니다",
        data=data,
    )


class SlotService:
    """
    자리와 배치 서비스.

    @param session_factory: DB 세션을 만드는 공장
    @param gpu: GPU 메모리의 전체 크기와 운영 모드별 예산
    @param speech_reserved_mb: 음성 서버의 몫으로 예산에서 떼어 두는 메모리(MB)
    """

    def __init__(
        self, *, session_factory: SessionFactory, gpu: GpuSettings, speech_reserved_mb: int = 0
    ) -> None:
        self._session_factory = session_factory
        self._gpu = gpu
        self._speech_reserved_mb = speech_reserved_mb

    async def get_board(self, mode: OperatingMode) -> SlotBoard:
        """
        운영 모드의 저장된 자리 배정과 GPU 메모리 셈을 내줍니다.

        @param mode: GPU 운영 모드
        """
        async with session_scope(self._session_factory) as session:
            current = await self._load_current(ModelsRepository(session), mode)
            return _board(mode, current, self._calculate(mode, current), saved=True)

    async def check(self, mode: OperatingMode, body: SlotAssignmentsBody) -> SlotBoard:
        """
        고친 조합을 저장하지 않고 셈만 해 봅니다. 화면이 저장 전에 남는 양과 넘는 양을 보여 줍니다.

        @param mode: GPU 운영 모드
        @param body: 바꿀 자리와 모델
        @raises ApiError 없는 자리·모델이거나 그 자리에 꽂을 수 없는 모델일 때
        """
        async with session_scope(self._session_factory) as session:
            models = ModelsRepository(session)
            current = await self._load_current(models, mode)
            merged = await self._merge(models, current, body)
            return _board(mode, merged, self._calculate(mode, merged), saved=False)

    async def save(self, mode: OperatingMode, body: SlotAssignmentsBody) -> SlotBoard:
        """
        자리 배정 묶음을 저장합니다. 예산을 넘는 조합은 저장하지 않습니다.

        @param mode: GPU 운영 모드
        @param body: 바꿀 자리와 모델
        @returns 저장한 뒤의 자리판
        @raises ApiError 예산을 넘을 때(409, 넘는 양을 함께 보냄), 없는 자리·모델일 때
        """
        async with session_scope(self._session_factory) as session:
            models = ModelsRepository(session)
            current = await self._load_current(models, mode)
            merged = await self._merge(models, current, body)
            report = self._calculate(mode, merged)

            # 예산을 넘으면 아무것도 바꾸지 않고 넘는 양을 알립니다.
            if not report.is_within_budget:
                raise _over_budget(report)

            # 바뀐 자리만 고치고 배치 기록을 남깁니다.
            changed: list[str] = []
            for slot_name, model in merged.items():
                before = current.get(slot_name)
                before_id = before.id if before is not None else None
                after_id = model.id if model is not None else None
                if before_id == after_id:
                    continue
                await models.assign_slot(mode, slot_name, after_id, budget=report.to_record())
                changed.append(slot_name)

            board = _board(mode, merged, report, saved=True)

        if changed:
            logger.info("자리 배정을 바꿨습니다: %s (%s)", ", ".join(changed), mode.value)
        return board

    async def swap_model(
        self, slot_name: str, from_model_id: uuid.UUID, to_model_id: uuid.UUID
    ) -> list[OperatingMode]:
        """
        자리에 꽂힌 모델을 다른 모델로 바꿉니다. 그 모델이 꽂혀 있는 운영 모드를 한 번에 바꿉니다.
        이전 모델은 지우지 않고, 배치 기록에 남겨 되돌릴 수 있게 합니다(TR-04).

        @param slot_name: 자리 이름
        @param from_model_id: 지금 꽂혀 있는 모델
        @param to_model_id: 새로 꽂을 모델
        @returns 바꾼 운영 모드. 그 모델이 어디에도 꽂혀 있지 않으면 빈 목록
        @raises ApiError 꽂을 수 없는 모델이거나(404, 409) 예산을 넘을 때(409). 아무것도 바꾸지 않습니다.
        """
        async with session_scope(self._session_factory) as session:
            models = ModelsRepository(session)
            target = await self._load_assignable(models, slot_name, to_model_id)

            # 1) 바꿀 운영 모드마다 새 조합을 셈합니다. 하나라도 예산을 넘으면 아무것도 바꾸지 않습니다.
            plans: list[tuple[OperatingMode, BudgetReport]] = []
            for mode in OperatingMode:
                current = await self._load_current(models, mode)
                held = current.get(slot_name)
                if held is None or held.id != from_model_id:
                    continue
                merged = {**current, slot_name: target}
                report = self._calculate(mode, merged)
                if not report.is_within_budget:
                    raise _over_budget(report, mode)
                plans.append((mode, report))

            # 2) 한 트랜잭션에서 모두 바꿉니다.
            for mode, report in plans:
                await models.assign_slot(mode, slot_name, target.id, budget=report.to_record())

        changed = [mode for mode, _ in plans]
        if changed:
            modes = ", ".join(mode.value for mode in changed)
            logger.info("자리의 모델을 교체했습니다: %s (%s)", slot_name, modes)
        return changed

    async def find_rollback_model(self, slot_name: str) -> ModelRow | None:
        """
        자리를 되돌리면 꽂힐 이전 모델을 찾습니다.

        @param slot_name: 자리 이름
        @returns 이전 모델. 바꾼 적이 없거나 이전 모델을 쓸 수 없으면 None
        """
        async with session_scope(self._session_factory) as session:
            models = ModelsRepository(session)
            steps = await self._rollback_steps(models, slot_name)
            if not steps:
                return None
            return steps[0][1]

    async def rollback(self, slot_name: str) -> list[OperatingMode]:
        """
        자리를 가장 나중에 바꾸기 전의 모델로 되돌립니다(TR-04 "명령 한 번으로 이전 버전 복구").
        되돌린 것도 배치 기록에 남으므로, 한 번 더 부르면 다시 새 모델로 돌아갑니다.

        @param slot_name: 자리 이름
        @returns 되돌린 운영 모드
        @raises ApiError 되돌릴 이전 모델이 없을 때(409), 예산을 넘을 때(409)
        """
        async with session_scope(self._session_factory) as session:
            models = ModelsRepository(session)
            steps = await self._rollback_steps(models, slot_name)
            if not steps:
                raise ApiError(
                    status.HTTP_409_CONFLICT,
                    "rollback_unavailable",
                    "되돌릴 이전 모델이 없습니다",
                    data={"slot": slot_name},
                )

            # 1) 되돌릴 운영 모드마다 조합을 셈합니다. 하나라도 예산을 넘으면 아무것도 바꾸지 않습니다.
            plans: list[tuple[OperatingMode, ModelRow, BudgetReport]] = []
            for mode, previous in steps:
                current = await self._load_current(models, mode)
                merged = {**current, slot_name: previous}
                report = self._calculate(mode, merged)
                if not report.is_within_budget:
                    raise _over_budget(report, mode)
                plans.append((mode, previous, report))

            # 2) 한 트랜잭션에서 모두 되돌립니다.
            for mode, previous, report in plans:
                await models.assign_slot(mode, slot_name, previous.id, budget=report.to_record())

        changed = [mode for mode, _, _ in plans]
        modes = ", ".join(mode.value for mode in changed)
        logger.info("자리를 이전 모델로 되돌렸습니다: %s (%s)", slot_name, modes)
        return changed

    async def list_deployments(self, limit: int) -> DeploymentList:
        """배치 기록을 새것부터 내줍니다."""
        async with session_scope(self._session_factory) as session:
            rows = await ModelsRepository(session).list_deployments(limit)
            items = [
                DeploymentView(
                    id=row.id,
                    operating_mode=OperatingMode(row.operating_mode),
                    slot=row.slot_name,
                    model_id=row.model_id,
                    previous_model_id=row.previous_model_id,
                    budget=dict(row.budget),
                    created_at=row.created_at,
                )
                for row in rows
            ]
        return DeploymentList(items=items)

    # ── 안쪽 ─────────────────────────────────────────────

    @staticmethod
    async def _rollback_steps(
        models: ModelsRepository, slot_name: str
    ) -> list[tuple[OperatingMode, ModelRow]]:
        """
        자리를 가장 나중에 바꾼 기록에서, 운영 모드마다 되돌릴 이전 모델을 찾습니다.

        @returns (운영 모드, 이전 모델)의 목록. 일반 모드가 맨 앞입니다. 이전 모델이 하나라도
            없거나(자리가 비어 있었음, 지워짐) 사용 가능이 아니면 빈 목록
        """
        steps: list[tuple[OperatingMode, ModelRow]] = []
        for deployment in await models.latest_deployments(slot_name):
            if deployment.previous_model_id is None:
                return []
            previous = await models.get(deployment.previous_model_id)
            if previous is None or previous.status != ModelStatus.AVAILABLE.value:
                return []
            if not await _adapter_is_ready(models, previous):
                return []
            steps.append((OperatingMode(deployment.operating_mode), previous))
        mode_order = list(OperatingMode)
        return sorted(steps, key=lambda step: mode_order.index(step[0]))

    def _calculate(
        self, mode: OperatingMode, assignments: Mapping[str, ModelRow | None]
    ) -> BudgetReport:
        """배정 묶음이 쓰는 GPU 메모리를 셈합니다."""
        budget_models = {
            slot_name: to_budget_model(row) if row is not None else None
            for slot_name, row in assignments.items()
        }
        return calculate_budget(
            budget_models,
            total_mb=self._gpu.total_memory_mb,
            budget_mb=self._gpu.budget_for(mode, reserved_mb=self._speech_reserved_mb),
        )

    @staticmethod
    async def _load_current(models: ModelsRepository, mode: OperatingMode) -> _Assignments:
        """저장된 배정을 자리 정의의 순서로 읽습니다. 배정한 적 없는 자리는 빈 자리입니다."""
        saved = {
            assignment.slot_name: assignment.model for assignment in await models.list_slots(mode)
        }
        return {definition.name: saved.get(definition.name) for definition in SLOT_DEFINITIONS}

    async def _merge(
        self, models: ModelsRepository, current: _Assignments, body: SlotAssignmentsBody
    ) -> _Assignments:
        """저장된 배정에 요청의 바뀐 자리를 덮어씁니다. 바뀐 자리의 모델만 확인합니다."""
        merged = dict(current)
        for slot_name, model_id in body.assignments.items():
            if slot_name not in merged:
                raise ApiError(
                    status.HTTP_422_UNPROCESSABLE_CONTENT,
                    "slot_unknown",
                    f"없는 자리입니다: {slot_name}",
                    data={"slot": slot_name},
                )
            if model_id is None:
                merged[slot_name] = None
                continue
            merged[slot_name] = await self._load_assignable(models, slot_name, model_id)
        return merged

    @staticmethod
    async def _load_assignable(
        models: ModelsRepository, slot_name: str, model_id: uuid.UUID
    ) -> ModelRow:
        """자리에 꽂을 수 있는 모델인지 확인하고 읽습니다."""
        row = await models.get(model_id)
        if row is None:
            raise ApiError(
                status.HTTP_404_NOT_FOUND, "model_not_found", f"없는 모델입니다: {model_id}"
            )

        # 검증을 다 지나 사용 가능한 모델만 자리에 넣습니다.
        if row.status != ModelStatus.AVAILABLE.value:
            raise ApiError(
                status.HTTP_409_CONFLICT,
                "model_not_available",
                "사용 가능 상태의 모델만 자리에 넣을 수 있습니다",
                data={"slot": slot_name, "status": row.status},
            )

        allowed = get_slot_definition(slot_name).kinds
        if not fits_slot_kinds(ModelKind(row.kind), allowed):
            raise ApiError(
                status.HTTP_409_CONFLICT,
                "model_kind_mismatch",
                "이 자리에 꽂을 수 없는 종류의 모델입니다",
                data={"slot": slot_name, "kind": row.kind},
            )
        # 어댑터는 바탕 모델과 함께 올릴 수 있을 때만 넣습니다.
        if not await _adapter_is_ready(models, row):
            raise ApiError(
                status.HTTP_409_CONFLICT,
                "adapter_base_unavailable",
                "바탕 모델이 사용 가능 상태인 GGUF 어댑터만 자리에 넣을 수 있습니다",
                data={"slot": slot_name},
            )
        return row
