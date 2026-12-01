"""
@file connectivity_service.py
@description service 계층 — 인터넷에 닿는지를 기억해 두고 알려 줍니다. 주 화면의 시스템 판이 보여 줍니다(WB-04).
@module backend.app.services.connectivity_service

상태를 묻는 요청을 붙잡지 않도록, 묻는 쪽에는 마지막으로 안 상태를 바로 돌려주고 오래됐으면 뒤에서 다시 알아봅니다.
웹 도구가 실제로 인터넷을 쓴 결과도 바로 반영합니다.
"""

import asyncio
import time
from collections.abc import Callable

from backend.app.ports.internet_probe import InternetProbe
from backend.app.schemas.health import InternetState


class ConnectivityService:
    """인터넷 연결 상태를 맡는 서비스."""

    def __init__(
        self,
        *,
        probe: InternetProbe,
        check_seconds: float,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        """
        @param probe: 인터넷에 닿는지 알아보는 탐침
        @param check_seconds: 다시 알아보는 간격(초). 0이면 알아보지 않고 웹 도구의 결과만 반영합니다.
        @param clock: 흐른 시간을 재는 시계
        """
        self._probe = probe
        self._check_seconds = check_seconds
        self._clock = clock
        self._state = InternetState.UNKNOWN
        self._known_at: float | None = None
        self._checking: asyncio.Task[None] | None = None

    def current(self) -> InternetState:
        """
        마지막으로 안 상태를 돌려줍니다. 오래됐으면 뒤에서 다시 알아보기 시작합니다.

        @returns: 온라인, 오프라인, 아직 모름
        """
        if self._is_stale() and self._checking is None:
            self._checking = asyncio.create_task(self._check())
        return self._state

    def note(self, *, is_online: bool) -> None:
        """
        웹 도구가 인터넷을 써 본 결과를 반영합니다.

        @param is_online: 인터넷에 닿았는지
        """
        self._state = InternetState.ONLINE if is_online else InternetState.OFFLINE
        self._known_at = self._clock()

    async def drain(self) -> None:
        """알아보는 중이면 끝나기를 기다립니다."""
        checking = self._checking
        if checking is not None:
            await asyncio.gather(checking, return_exceptions=True)

    async def aclose(self) -> None:
        """알아보는 중이면 그만둡니다."""
        checking = self._checking
        if checking is None:
            return
        checking.cancel()
        await asyncio.gather(checking, return_exceptions=True)

    def _is_stale(self) -> bool:
        """다시 알아볼 때가 됐는지 봅니다."""
        if self._check_seconds <= 0:
            return False
        if self._known_at is None:
            return True
        return self._clock() - self._known_at >= self._check_seconds

    async def _check(self) -> None:
        """탐침으로 한 번 알아보고 결과를 적습니다."""
        try:
            self.note(is_online=await self._probe.is_reachable())
        finally:
            self._checking = None
