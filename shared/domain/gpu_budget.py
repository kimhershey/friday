"""
@file gpu_budget.py
@description 공용 낱말(CMN) — 자리 배정 묶음이 GPU 메모리 예산 안에 드는지 셈합니다(EX-05).
@module shared.domain.gpu_budget

백엔드는 저장하기 전에 이 셈으로 거부할지 정하고, 작업 실행기의 GPU 관리자는 모델을 올리기 전에
같은 셈으로 한 번 더 확인합니다. 두 곳의 답이 달라지지 않도록 셈은 여기에만 둡니다.
DB도 GPU도 건드리지 않는 순수한 계산입니다.
"""

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from shared.domain.models import SLOT_DEFINITIONS, SlotDefinition

_BYTES_PER_MB = 1024 * 1024

# 실측값이 없을 때의 어림: 파일 크기에 컨텍스트와 실행 버퍼 몫을 더합니다.
_ESTIMATE_FILE_RATIO = 1.15
_ESTIMATE_OVERHEAD_MB = 512

# 등록부의 실측값(measurements)에서 GPU 메모리를 적는 이름.
MEASURED_GPU_MEMORY_KEY = "gpu_memory_mb"
# 어댑터의 실측값에 바탕 모델의 파일 크기를 적는 이름. 어댑터는 바탕 모델과 함께 올라가므로,
# 잰 값이 없을 때 두 파일의 크기를 더해 어림합니다.
BASE_SIZE_BYTES_KEY = "base_size_bytes"


@dataclass(frozen=True)
class BudgetModel:
    """
    셈에 넣는 모델 하나.

    @param model_id: 모델 번호(글)
    @param size_bytes: 파일 크기. 모르면 None
    @param measurements: 등록부의 실측값
    """

    model_id: str
    size_bytes: int | None
    measurements: Mapping[str, Any]


@dataclass(frozen=True)
class MemoryNeed:
    """
    모델 하나가 쓰는 GPU 메모리.

    @param megabytes: 메모리(MB)
    @param is_estimated: 실측값이 없어 파일 크기로 어림했는지
    """

    megabytes: int
    is_estimated: bool


@dataclass(frozen=True)
class SlotLoad:
    """
    자리 하나가 예산에서 차지하는 몫.

    @param slot_name: 자리 이름
    @param model_id: 이 자리에서 실제로 쓰는 모델. 없으면 None
    @param memory_mb: 이 자리가 더 쓰는 메모리. 다른 자리와 모델을 함께 쓰면 0
    @param is_estimated: 메모리가 어림값인지
    @param shared_from: 모델을 함께 쓰는 자리의 이름. 함께 쓰지 않으면 None
    @param uses_gpu: GPU 예산에 넣어 셈하는 자리인지
    """

    slot_name: str
    model_id: str | None
    memory_mb: int
    is_estimated: bool
    shared_from: str | None
    uses_gpu: bool


@dataclass(frozen=True)
class BudgetReport:
    """
    자리 배정 묶음의 셈 결과.

    @param total_mb: GPU 메모리 전체
    @param budget_mb: 프라이데이가 쓸 수 있는 예산
    @param used_mb: 이 조합이 쓰는 메모리
    @param slots: 자리별 몫(자리 정의의 순서)
    """

    total_mb: int
    budget_mb: int
    used_mb: int
    slots: tuple[SlotLoad, ...]

    @property
    def remaining_mb(self) -> int:
        """예산까지 남은 메모리. 넘었으면 0."""
        return max(self.budget_mb - self.used_mb, 0)

    @property
    def over_mb(self) -> int:
        """예산을 넘은 메모리. 넘지 않았으면 0."""
        return max(self.used_mb - self.budget_mb, 0)

    @property
    def is_within_budget(self) -> bool:
        """예산 안에 드는지."""
        return self.used_mb <= self.budget_mb

    def to_record(self) -> dict[str, int]:
        """배치 기록에 남기는 요약."""
        return {"total_mb": self.total_mb, "budget_mb": self.budget_mb, "used_mb": self.used_mb}


def estimate_memory(model: BudgetModel) -> MemoryNeed:
    """
    모델이 쓰는 GPU 메모리를 구합니다. 가져올 때 잰 값이 있으면 그 값을, 없으면 파일 크기로 어림합니다.

    @param model: 셈에 넣는 모델
    @returns 메모리와 어림 여부
    """
    measured = model.measurements.get(MEASURED_GPU_MEMORY_KEY)
    if isinstance(measured, int | float) and measured > 0:
        return MemoryNeed(megabytes=math.ceil(measured), is_estimated=False)

    if model.size_bytes is None:
        return MemoryNeed(megabytes=0, is_estimated=True)

    # 어댑터는 바탕 모델과 함께 올라가므로 바탕 모델의 크기를 더합니다.
    total_bytes = model.size_bytes
    base_bytes = model.measurements.get(BASE_SIZE_BYTES_KEY)
    if isinstance(base_bytes, int) and base_bytes > 0:
        total_bytes += base_bytes
    file_mb = total_bytes / _BYTES_PER_MB
    estimated = math.ceil(file_mb * _ESTIMATE_FILE_RATIO) + _ESTIMATE_OVERHEAD_MB
    return MemoryNeed(megabytes=estimated, is_estimated=True)


def _resolve_slot(
    definition: SlotDefinition, assignments: Mapping[str, BudgetModel | None]
) -> tuple[BudgetModel | None, str | None]:
    """자리에서 실제로 쓰는 모델과, 빌려 쓰는 자리의 이름을 구합니다."""
    own = assignments.get(definition.name)
    if own is not None:
        return own, None
    if definition.shares_with is None:
        return None, None
    borrowed = assignments.get(definition.shares_with)
    if borrowed is None:
        return None, None
    return borrowed, definition.shares_with


def calculate_budget(
    assignments: Mapping[str, BudgetModel | None],
    *,
    total_mb: int,
    budget_mb: int,
    definitions: Sequence[SlotDefinition] = SLOT_DEFINITIONS,
) -> BudgetReport:
    """
    자리 배정 묶음이 쓰는 GPU 메모리를 셈합니다.

    같은 모델을 여러 자리에 꽂으면 한 번만 올리므로 한 번만 셉니다. 비워 둔 자리가 다른 자리와
    모델을 함께 쓰도록 정의돼 있으면 그 자리의 모델을 빌려 쓰는 것으로 봅니다.

    @param assignments: 자리 이름과 꽂을 모델. 비울 자리는 None이거나 빠져 있습니다.
    @param total_mb: GPU 메모리 전체
    @param budget_mb: 이 운영 모드의 예산
    @param definitions: 자리 정의
    @returns 셈 결과
    """
    counted: dict[str, str] = {}
    loads: list[SlotLoad] = []
    used_mb = 0

    for definition in definitions:
        model, borrowed_from = _resolve_slot(definition, assignments)

        # 빈 자리와 GPU를 쓰지 않는 자리는 예산에 넣지 않습니다.
        if model is None or not definition.uses_gpu:
            loads.append(
                SlotLoad(
                    slot_name=definition.name,
                    model_id=model.model_id if model is not None else None,
                    memory_mb=0,
                    is_estimated=False,
                    shared_from=borrowed_from,
                    uses_gpu=definition.uses_gpu,
                )
            )
            continue

        # 앞 자리에서 이미 센 모델은 다시 세지 않습니다.
        first_slot = counted.get(model.model_id)
        if first_slot is not None:
            loads.append(
                SlotLoad(
                    slot_name=definition.name,
                    model_id=model.model_id,
                    memory_mb=0,
                    is_estimated=False,
                    shared_from=borrowed_from or first_slot,
                    uses_gpu=True,
                )
            )
            continue

        need = estimate_memory(model)
        counted[model.model_id] = definition.name
        used_mb += need.megabytes
        loads.append(
            SlotLoad(
                slot_name=definition.name,
                model_id=model.model_id,
                memory_mb=need.megabytes,
                is_estimated=need.is_estimated,
                shared_from=None,
                uses_gpu=True,
            )
        )

    return BudgetReport(total_mb=total_mb, budget_mb=budget_mb, used_mb=used_mb, slots=tuple(loads))
