"""
@file health_service.py
@description service 계층 — 백엔드와 그 주변 구성 요소의 상태를 모읍니다.
@module backend.app.services.health_service
"""

import asyncio
import logging

from backend.app.repositories.health_repository import HealthRepository
from backend.app.schemas.health import ComponentState, ReadinessResponse
from backend.app.services.connectivity_service import ConnectivityService
from backend.app.services.host_connection_service import HostConnectionService

logger = logging.getLogger(__name__)

_DATABASE_PING_TIMEOUT_SECONDS = 3.0


class HealthService:
    """상태 점검 서비스."""

    def __init__(
        self,
        health_repository: HealthRepository,
        host_connection_service: HostConnectionService,
        connectivity_service: ConnectivityService,
    ) -> None:
        self._health_repository = health_repository
        self._host_connection_service = host_connection_service
        self._connectivity_service = connectivity_service

    async def check_readiness(self) -> ReadinessResponse:
        """
        백엔드가 요청을 처리할 준비가 됐는지 확인합니다.

        @returns: 구성 요소별 상태
        """
        database_state = await self._check_database()

        host_agent_state = ComponentState.DOWN
        if self._host_connection_service.is_connected:
            host_agent_state = ComponentState.OK

        # 백엔드 자신의 준비 여부는 DB로 정합니다. 호스트 에이전트는 따로 보여 주기만 합니다.
        return ReadinessResponse(
            status=database_state,
            database=database_state,
            host_agent=host_agent_state,
            # 인터넷은 마지막으로 안 상태를 바로 답합니다. 이 요청을 붙잡지 않습니다.
            internet=self._connectivity_service.current(),
        )

    async def _check_database(self) -> ComponentState:
        try:
            async with asyncio.timeout(_DATABASE_PING_TIMEOUT_SECONDS):
                await self._health_repository.ping()
        except Exception:
            logger.warning("DB 상태 점검 실패", exc_info=True)
            return ComponentState.DOWN
        return ComponentState.OK
