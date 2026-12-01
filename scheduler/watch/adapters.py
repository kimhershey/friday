"""
@file adapters.py
@description 프로세스 감시(SCH-WATCH) — 프로세스 실행, HTTP 상태 점검, 알림의 구현입니다.
@module scheduler.watch.adapters
"""

import asyncio
import logging
import os

import httpx

from scheduler.watch.ports import FailureNotifier, HealthChecker, ManagedProcess, ProcessLauncher
from scheduler.watch.registry import ExecutionUnitSpec

logger = logging.getLogger(__name__)


class AsyncioProcessLauncher(ProcessLauncher):
    """asyncio의 자식 프로세스로 실행 단위를 띄우는 구현. 셸을 거치지 않습니다."""

    async def start(self, spec: ExecutionUnitSpec) -> ManagedProcess:
        # 부모의 환경변수에 실행 단위가 선언한 값을 더해 넘깁니다.
        environment = {**os.environ, **spec.environment}
        process = await asyncio.create_subprocess_exec(
            *spec.command,
            cwd=spec.working_dir,
            env=environment,
            stdin=asyncio.subprocess.DEVNULL,
        )
        return process


class HttpHealthChecker(HealthChecker):
    """상태 점검 주소에 HTTP GET을 보내 2xx면 정상으로 보는 구현."""

    def __init__(self, timeout_seconds: float) -> None:
        """
        @param timeout_seconds: 응답을 기다리는 시간
        """
        self._client = httpx.AsyncClient(timeout=timeout_seconds, trust_env=False)

    async def is_healthy(self, spec: ExecutionUnitSpec) -> bool:
        # 상태 점검 주소가 없는 실행 단위는 프로세스가 살아 있으면 정상입니다.
        if spec.health_url is None:
            return True

        try:
            response = await self._client.get(spec.health_url)
        except httpx.HTTPError:
            return False
        return response.is_success

    async def aclose(self) -> None:
        """HTTP 연결을 닫습니다."""
        await self._client.aclose()


class LoggingFailureNotifier(FailureNotifier):
    """
    반복 실패를 로그로 남기는 구현.

    호스트 에이전트의 알림 통로(IF-08)가 생기면 음성과 화면으로 알리는 구현을 더합니다.
    """

    async def notify_repeated_failure(self, spec: ExecutionUnitSpec, failure_count: int) -> None:
        logger.error(
            "%s(%s)가 반복해서 실패했습니다(%d회). 로그를 확인하세요.",
            spec.name,
            spec.unit_id,
            failure_count,
        )
