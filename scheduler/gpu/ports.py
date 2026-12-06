"""
@file ports.py
@description GPU 관리자(SCH-GPU) — GPU 메모리를 재는 약속입니다.
@module scheduler.gpu.ports

GPU를 재는 도구(nvidia-smi 등)는 어댑터 뒤에 둡니다(규칙 7). 어느 GPU인지는 묻지 않고
이 PC의 GPU 메모리를 통틀어 잽니다(규칙 5).
"""

from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True)
class GpuMemory:
    """
    GPU 메모리의 지금 상태.

    @param used_mb: 쓰고 있는 메모리(MB)
    @param total_mb: 전체 메모리(MB)
    """

    used_mb: int
    total_mb: int


class GpuProbe(Protocol):
    """GPU 메모리를 재는 약속."""

    async def read(self) -> GpuMemory | None:
        """
        GPU 메모리를 잽니다.

        @returns 지금 상태. 잴 수 없으면(도구가 없거나 GPU가 없음) None
        """
        ...


class RunningProgramProbe(Protocol):
    """켜져 있는 프로그램을 알아내는 약속. GPU를 양보할 프로그램이 켜져 있는지 볼 때 씁니다(NF-03)."""

    async def list_names(self) -> frozenset[str] | None:
        """
        켜져 있는 프로그램의 실행 파일 이름을 모읍니다. 프라이데이가 띄운 프로세스는 빼고 내줍니다.

        @returns 실행 파일의 이름들. 알아낼 수 없으면 None
        """
        ...
