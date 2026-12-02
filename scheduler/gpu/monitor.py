"""
@file monitor.py
@description GPU 관리자(SCH-GPU) — GPU 메모리를 정해진 간격으로 재서 백엔드가 읽을 자리에 적어 둡니다.
@module scheduler.gpu.monitor

재는 것은 포트(GpuProbe) 뒤의 도구가 하고, 여기서는 간격을 지키고 값을 settings 테이블에 적기만 합니다.
GPU나 재는 도구가 없어도 "잴 수 없음"을 적어, 백엔드가 낡은 값과 구분하게 합니다.
"""

import asyncio
import contextlib
import logging
from collections.abc import Callable
from datetime import UTC, datetime

from scheduler.gpu.ports import GpuProbe
from shared.db.engine import SessionFactory, session_scope
from shared.db.repositories.settings_repository import SettingsRepository
from shared.domain.gpu_status import GPU_MEMORY_SETTING_KEY, GpuMemoryStatus

logger = logging.getLogger(__name__)


def _utc_now() -> datetime:
    return datetime.now(UTC)


class GpuMemoryMonitor:
    """
    GPU 메모리를 재서 알리는 감시기.

    @param probe: GPU 메모리를 재는 도구
    @param session_factory: DB 세션을 만드는 공장
    @param interval_seconds: 재는 간격. 0이면 재지 않습니다.
    @param now: 지금 시각을 내주는 함수(테스트에서 바꿉니다)
    """

    def __init__(
        self,
        *,
        probe: GpuProbe,
        session_factory: SessionFactory,
        interval_seconds: float,
        now: Callable[[], datetime] = _utc_now,
    ) -> None:
        self._probe = probe
        self._session_factory = session_factory
        self._interval_seconds = interval_seconds
        self._now = now

    @property
    def is_enabled(self) -> bool:
        """재도록 설정됐는지."""
        return self._interval_seconds > 0

    async def run(self, stop_event: asyncio.Event) -> None:
        """
        멈추라는 신호가 올 때까지 간격마다 재서 적습니다.

        @param stop_event: 켜지면 멈춥니다.
        """
        if not self.is_enabled:
            logger.info("GPU 메모리 감시를 껐습니다(간격 0)")
            return
        while not stop_event.is_set():
            try:
                await self.measure_once()
            except Exception:
                logger.exception("GPU 메모리를 재서 적다 오류가 났습니다")
            with contextlib.suppress(TimeoutError):
                async with asyncio.timeout(self._interval_seconds):
                    await stop_event.wait()

    async def measure_once(self) -> GpuMemoryStatus:
        """
        한 번 재서 settings 테이블에 적습니다.

        @returns 적은 값. 잴 수 없었으면 값이 빈 채로 적습니다.
        """
        # 1) 잽니다. 도구가 없거나 GPU가 없으면 None이 옵니다.
        memory = await self._probe.read()
        status = GpuMemoryStatus(
            measured_at=self._now(),
            used_mb=memory.used_mb if memory is not None else None,
            total_mb=memory.total_mb if memory is not None else None,
        )

        # 2) 백엔드가 읽을 자리에 덮어씁니다.
        async with session_scope(self._session_factory) as session:
            await SettingsRepository(session).set(GPU_MEMORY_SETTING_KEY, status.to_setting())
        return status
