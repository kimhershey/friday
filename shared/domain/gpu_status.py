"""
@file gpu_status.py
@description 공용 낱말(CMN) — 작업 실행기가 잰 GPU 메모리를 백엔드에 알리는 모양입니다.
@module shared.domain.gpu_status

작업 실행기의 GPU 관리자(SCH-GPU)만 GPU를 잽니다(규칙 5, 7). 잰 값은 settings 테이블의 한 줄에
적어 두고, 백엔드는 그 줄을 읽어 시스템 판과 PC 상태 조회에 씁니다. 잰 시각을 함께 적어,
작업 실행기가 멈춰 값이 낡았으면 백엔드가 모른다고 답하게 합니다.
"""

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

# 마지막으로 잰 GPU 메모리를 적어 두는 설정 키(settings 테이블).
GPU_MEMORY_SETTING_KEY = "gpu.memory_status"


@dataclass(frozen=True)
class GpuMemoryStatus:
    """
    한 번 잰 GPU 메모리.

    @param measured_at: 잰 시각(시간대가 있는 값)
    @param used_mb: 쓰고 있는 메모리(MB). 잴 수 없었으면 None
    @param total_mb: 전체 메모리(MB). 잴 수 없었으면 None
    """

    measured_at: datetime
    used_mb: int | None
    total_mb: int | None

    @property
    def is_available(self) -> bool:
        """값을 쟀는지. GPU나 재는 도구가 없으면 False입니다."""
        return self.used_mb is not None and self.total_mb is not None and self.total_mb > 0

    def is_fresh(self, now: datetime, max_age_seconds: float) -> bool:
        """
        아직 믿을 만큼 새 값인지 봅니다.

        @param now: 지금 시각(시간대가 있는 값)
        @param max_age_seconds: 이보다 오래된 값은 낡은 것으로 봅니다.
        """
        return now - self.measured_at <= timedelta(seconds=max_age_seconds)

    def to_setting(self) -> dict[str, Any]:
        """settings 테이블에 적을 값으로 바꿉니다."""
        return {
            "measured_at": self.measured_at.isoformat(),
            "used_mb": self.used_mb,
            "total_mb": self.total_mb,
        }


def _whole_number(value: object) -> int | None:
    """0 이상의 정수만 받아들입니다. bool은 수로 보지 않습니다."""
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        return None
    return value


def parse_gpu_memory_status(value: object) -> GpuMemoryStatus | None:
    """
    settings 테이블에서 읽은 값을 풉니다.

    @param value: 저장된 값
    @returns 잰 값. 없거나 모양이 다르면 None
    """
    if not isinstance(value, dict):
        return None
    raw_time = value.get("measured_at")
    if not isinstance(raw_time, str):
        return None
    try:
        measured_at = datetime.fromisoformat(raw_time)
    except ValueError:
        return None
    # 시간대가 없는 시각은 지금과 견줄 수 없으므로 버립니다.
    if measured_at.tzinfo is None:
        return None
    return GpuMemoryStatus(
        measured_at=measured_at,
        used_mb=_whole_number(value.get("used_mb")),
        total_mb=_whole_number(value.get("total_mb")),
    )
