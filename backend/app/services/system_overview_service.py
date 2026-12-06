"""
@file system_overview_service.py
@description service 계층 — 시스템 판에 보일 운영 모드, GPU 메모리, 대화 모델을 모읍니다.
@module backend.app.services.system_overview_service

GPU는 백엔드가 직접 재지 않습니다. 작업 실행기의 GPU 관리자가 재서 settings 테이블에 적어 둔 값을
읽고(규칙 5, 7), 그 값이 낡았으면 모른다고 답합니다.
"""

from collections.abc import Callable
from datetime import UTC, datetime

from backend.app.schemas.system import GpuMemoryView, SystemOverviewResponse
from shared.config.settings import GpuSettings
from shared.db.engine import SessionFactory, session_scope
from shared.db.repositories.models_repository import ModelsRepository
from shared.db.repositories.settings_repository import SettingsRepository
from shared.domain.gpu_status import GPU_MEMORY_SETTING_KEY, parse_gpu_memory_status
from shared.domain.operating_mode import (
    OPERATING_MODE_SETTING_KEY,
    OperatingMode,
    parse_operating_mode,
)
from shared.domain.yield_policy import YIELDING_TO_SETTING_KEY

# 시스템 판의 "모델" 줄에 보일 자리.
MAIN_MODEL_SLOT = "chat_main"


def _utc_now() -> datetime:
    return datetime.now(UTC)


def _yielding_program(mode: OperatingMode, stored: object) -> str | None:
    """양보하고 있는 프로그램의 이름을 고릅니다. 일반 모드이거나 적힌 것이 글이 아니면 없는 것으로 봅니다."""
    if mode is OperatingMode.NORMAL or not isinstance(stored, str):
        return None
    return stored


class SystemOverviewService:
    """
    시스템 판의 값을 읽는 서비스.

    @param session_factory: DB 세션을 만드는 공장
    @param gpu: GPU 설정(잰 값을 믿는 시간)
    @param now: 지금 시각을 내주는 함수(테스트에서 바꿉니다)
    """

    def __init__(
        self,
        *,
        session_factory: SessionFactory,
        gpu: GpuSettings,
        now: Callable[[], datetime] = _utc_now,
    ) -> None:
        self._session_factory = session_factory
        self._gpu = gpu
        self._now = now

    async def read(self) -> SystemOverviewResponse:
        """
        지금의 운영 모드, GPU 메모리, 대화 모델을 읽습니다.

        @returns 시스템 판에 보일 값
        """
        async with session_scope(self._session_factory) as session:
            settings = SettingsRepository(session)
            # 1) 운영 모드. 적힌 것이 없으면 일반 모드입니다.
            mode = parse_operating_mode(await settings.get(OPERATING_MODE_SETTING_KEY))
            yielding_to = await settings.get(YIELDING_TO_SETTING_KEY)
            # 2) 작업 실행기가 마지막으로 잰 GPU 메모리.
            gpu_value = await settings.get(GPU_MEMORY_SETTING_KEY)
            # 3) 그 모드에서 대화 자리에 꽂힌 모델.
            assignment = await ModelsRepository(session).get_slot(mode, MAIN_MODEL_SLOT)
            main_model = assignment.model.name if assignment.model is not None else None

        return SystemOverviewResponse(
            operating_mode=mode,
            yielding_to=_yielding_program(mode, yielding_to),
            gpu_memory=self._fresh_gpu_memory(gpu_value),
            main_model=main_model,
        )

    async def read_gpu_memory(self) -> GpuMemoryView | None:
        """
        GPU 메모리만 읽습니다. PC 상태 조회 도구가 씁니다.

        @returns GPU 메모리. 재지 못했거나 낡았으면 None
        """
        async with session_scope(self._session_factory) as session:
            gpu_value = await SettingsRepository(session).get(GPU_MEMORY_SETTING_KEY)
        return self._fresh_gpu_memory(gpu_value)

    def _fresh_gpu_memory(self, value: object) -> GpuMemoryView | None:
        """저장된 값이 쓸 만하면 화면에 보일 모양으로 바꿉니다."""
        status = parse_gpu_memory_status(value)
        if status is None or not status.is_available:
            return None
        # 작업 실행기가 멈췄으면 값이 낡습니다. 낡은 값을 지금 값처럼 보이지 않습니다.
        if not status.is_fresh(self._now(), self._gpu.status_max_age_seconds):
            return None
        if status.used_mb is None or status.total_mb is None:
            return None
        return GpuMemoryView(used_mb=status.used_mb, total_mb=status.total_mb)
