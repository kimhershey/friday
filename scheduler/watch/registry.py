"""
@file registry.py
@description 프로세스 감시(SCH-WATCH-01) — 감시할 실행 단위의 등록부와 시작 순서입니다.
@module scheduler.watch.registry

감시할 프로세스를 코드에 고정하지 않고 등록 목록으로 관리합니다(PRE-05).
실행 방법, 띄우는 조건, 운영 모드별 동작을 실행 단위마다 선언합니다.
"""

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path
from types import MappingProxyType

from scheduler.modes import OperatingMode


class ModeAction(StrEnum):
    """운영 모드에서 실행 단위를 어떻게 둘지."""

    RUN = "run"
    STOP = "stop"


def _always_enabled() -> bool:
    return True


_RUN_IN_ALL_MODES: Mapping[OperatingMode, ModeAction] = MappingProxyType(
    dict.fromkeys(OperatingMode, ModeAction.RUN)
)


@dataclass(frozen=True)
class ExecutionUnitSpec:
    """
    감시할 실행 단위 하나의 선언.

    @param unit_id: 설계의 실행 단위 식별자(예: EU-02)
    @param name: 로그와 상태에 쓰는 이름(예: backend)
    @param command: 실행 방법. 셸을 거치지 않고 그대로 실행합니다.
    @param working_dir: 실행할 디렉터리
    @param start_order: 시작 순서. 작은 값이 먼저 뜹니다.
    @param health_url: 상태 점검 주소. 없으면 프로세스가 살아 있는지만 봅니다.
    @param is_enabled: 띄우는 조건. False를 돌려주는 동안에는 띄우지 않습니다.
    @param mode_actions: 운영 모드별 동작. 적지 않은 모드에서는 띄웁니다.
    @param environment: 자식 프로세스에 더할 환경변수
    """

    unit_id: str
    name: str
    command: tuple[str, ...]
    working_dir: Path
    start_order: int
    health_url: str | None = None
    is_enabled: Callable[[], bool] = _always_enabled
    mode_actions: Mapping[OperatingMode, ModeAction] = _RUN_IN_ALL_MODES
    environment: Mapping[str, str] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not self.command:
            raise ValueError(f"실행 방법이 비어 있습니다: {self.unit_id}")

    def should_run(self, mode: OperatingMode) -> bool:
        """
        지금 운영 모드에서 이 실행 단위를 띄워 둘지 판단합니다.

        @param mode: 현재 운영 모드
        @returns: 띄워 두어야 하면 True
        """
        if not self.is_enabled():
            return False
        return self.mode_actions.get(mode, ModeAction.RUN) is ModeAction.RUN


class UnitRegistry:
    """감시할 실행 단위의 등록부."""

    def __init__(self) -> None:
        self._specs: dict[str, ExecutionUnitSpec] = {}

    def register(self, spec: ExecutionUnitSpec) -> None:
        """
        실행 단위를 등록합니다.

        @param spec: 실행 단위의 선언
        @raises ValueError: 같은 식별자를 두 번 등록할 때
        """
        if spec.unit_id in self._specs:
            raise ValueError(f"이미 등록된 실행 단위입니다: {spec.unit_id}")
        self._specs[spec.unit_id] = spec

    def in_start_order(self) -> list[ExecutionUnitSpec]:
        """
        시작 순서대로 늘어놓은 실행 단위 목록.

        @returns: 시작 순서(같으면 식별자) 순의 목록
        """
        return sorted(self._specs.values(), key=lambda spec: (spec.start_order, spec.unit_id))

    def __len__(self) -> int:
        return len(self._specs)
