"""
@file ports.py
@description 프로세스 감시(SCH-WATCH) — 감시기가 기대는 바깥 약속(프로세스 실행, 상태 점검, 알림)입니다.
@module scheduler.watch.ports
"""

from typing import Protocol

from scheduler.watch.registry import ExecutionUnitSpec


class ManagedProcess(Protocol):
    """감시기가 띄운 프로세스 하나."""

    @property
    def pid(self) -> int:
        """프로세스 식별 값."""
        ...

    @property
    def returncode(self) -> int | None:
        """끝났으면 종료 코드, 아직 돌고 있으면 None."""
        ...

    async def wait(self) -> int:
        """
        프로세스가 끝날 때까지 기다립니다.

        @returns: 종료 코드
        """
        ...

    def terminate(self) -> None:
        """프로세스에 끝내라고 요청합니다."""
        ...

    def kill(self) -> None:
        """프로세스를 강제로 끝냅니다."""
        ...


class ProcessLauncher(Protocol):
    """실행 단위를 프로세스로 띄우는 약속."""

    async def start(self, spec: ExecutionUnitSpec) -> ManagedProcess:
        """
        실행 단위를 띄웁니다.

        @param spec: 실행 단위의 선언
        @returns: 띄운 프로세스
        @raises OSError: 실행 파일이 없거나 띄우지 못했을 때
        """
        ...


class HealthChecker(Protocol):
    """실행 단위가 응답하는지 확인하는 약속."""

    async def is_healthy(self, spec: ExecutionUnitSpec) -> bool:
        """
        실행 단위가 응답하는지 확인합니다. 프로세스는 살아 있다고 보고 부릅니다.

        @param spec: 실행 단위의 선언
        @returns: 응답하면 True
        """
        ...


class FailureNotifier(Protocol):
    """반복해서 실패한 실행 단위를 사용자에게 알리는 약속(PW-07)."""

    async def notify_repeated_failure(self, spec: ExecutionUnitSpec, failure_count: int) -> None:
        """
        실행 단위가 반복해서 실패했음을 알립니다.

        @param spec: 실행 단위의 선언
        @param failure_count: 정해진 시간 안에 실패한 횟수
        """
        ...
