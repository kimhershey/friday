"""
@file plan.py
@description GPU 관리자(SCH-GPU-01) — 자리 배정에서 어떤 추론 서버를 띄워 둘지 정하는 순수한 계산입니다.
@module scheduler.gpu.plan

백엔드가 저장 전에 한 예산 셈(`shared.domain.gpu_budget`)을 올리기 전에 한 번 더 따릅니다.
예산이 줄었거나 실측값이 바뀌어 넘치게 됐다면, 자리 정의의 앞 순서부터 예산에 드는 만큼만 올립니다.
"""

from collections.abc import Mapping
from dataclasses import dataclass

from shared.domain.gpu_budget import BudgetReport
from shared.domain.models import SLOT_DEFINITIONS


@dataclass(frozen=True)
class ModelSource:
    """
    자리에 꽂힌 모델을 올리는 데 필요한 값.

    @param model_id: 모델 번호(글). 추론 서버의 별칭으로 써서 백엔드가 올라온 모델을 확인합니다.
    @param storage_key: Data Storage의 저장 키. 어댑터를 쓰는 배정이면 바탕 모델의 파일입니다.
    @param context_size: 운영 컨텍스트 길이(토큰)
    @param adapter_storage_key: 바탕 모델과 함께 올릴 어댑터 파일의 저장 키. 없으면 None
    """

    model_id: str
    storage_key: str
    context_size: int
    adapter_storage_key: str | None = None


@dataclass(frozen=True)
class ServerPlan:
    """
    띄워 둘 추론 서버 하나.

    @param slot: 자리 이름
    @param source: 올릴 모델
    @param port: 서버가 열 포트
    """

    slot: str
    source: ModelSource
    port: int


@dataclass(frozen=True)
class ServerPlanResult:
    """
    계획의 결과.

    @param plans: 띄워 둘 서버(자리 정의의 순서)
    @param over_budget_slots: 예산에 들지 않아 올리지 않는 자리
    """

    plans: tuple[ServerPlan, ...]
    over_budget_slots: tuple[str, ...]


def plan_servers(
    report: BudgetReport,
    sources: Mapping[str, ModelSource],
    ports: Mapping[str, int],
) -> ServerPlanResult:
    """
    예산 셈의 결과에서 띄워 둘 추론 서버를 고릅니다.

    @param report: 자리 배정 묶음의 예산 셈
    @param sources: 자리 이름과 그 자리에 직접 꽂힌 모델
    @param ports: 추론 서버가 있는 자리와 포트
    @returns 띄워 둘 서버와 예산에 들지 않는 자리
    """
    server_slots = {
        definition.name for definition in SLOT_DEFINITIONS if definition.has_inference_server
    }
    plans: list[ServerPlan] = []
    over_budget: list[str] = []
    running_total_mb = 0

    for load in report.slots:
        # 메모리를 더 쓰지 않는 자리(빈 자리, 모델을 함께 쓰는 자리, CPU 자리)는 서버도 따로 없습니다.
        if load.memory_mb == 0 and (load.shared_from is not None or load.model_id is None):
            continue

        # 앞 순서부터 쌓아 예산을 넘기 시작한 자리는 올리지 않습니다.
        running_total_mb += load.memory_mb
        if load.uses_gpu and running_total_mb > report.budget_mb:
            running_total_mb -= load.memory_mb
            over_budget.append(load.slot_name)
            continue

        source = sources.get(load.slot_name)
        port = ports.get(load.slot_name)
        if load.slot_name not in server_slots or source is None or port is None:
            continue
        plans.append(ServerPlan(slot=load.slot_name, source=source, port=port))

    return ServerPlanResult(plans=tuple(plans), over_budget_slots=tuple(over_budget))
