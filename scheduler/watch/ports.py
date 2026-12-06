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


class UnitFailureNotifier(Protocol):
    """감시기 밖에서 띄우는 실행 단위(추론 서버, 음성 서버)의 반복 실패를 알리는 약속(PW-07)."""

    async def notify_unit(self, unit_name: str, failure_count: int) -> None:
        """
        이름으로 가리키는 실행 단위가 반복해서 실패했음을 알립니다.

        @param unit_name: 실행 단위의 이름(예: llama-chat_main, stt)
        @param failure_count: 정해진 시간 안에 실패한 횟수
        """
        ...


class TroubleDialog(Protocol):
    """화면에 알림 창을 띄우는 약속. 다른 구성 요소가 모두 멈춰도 작업 실행기 혼자 띄울 수 있어야 합니다."""

    def show(self, title: str, message: str) -> None:
        """
        알림 창을 띄웁니다. 사용자가 닫기를 기다리지 않고 바로 돌아옵니다.

        @param title: 창의 제목
        @param message: 알리는 글
        """
        ...
