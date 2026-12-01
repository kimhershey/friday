"""
@file supervisor.py
@description 프로세스 감시(SCH-WATCH-02) — 실행 단위를 순서대로 띄우고, 점검하고, 멈추면 다시 띄웁니다.
@module scheduler.watch.supervisor

PC를 켜면 모든 구성 요소가 뜨고(PW-05), 강제로 끝내도 다시 뜨게(PW-07) 하는 부분입니다.
"""

import asyncio
import contextlib
import logging
import time
from collections.abc import Callable
from dataclasses import dataclass
from enum import StrEnum

from scheduler.modes import OperatingMode
from scheduler.watch.ports import FailureNotifier, HealthChecker, ManagedProcess, ProcessLauncher
from scheduler.watch.registry import ExecutionUnitSpec, UnitRegistry
from scheduler.watch.restart_policy import RestartPolicy, RestartTracker

logger = logging.getLogger(__name__)


class UnitState(StrEnum):
    """실행 단위 하나의 감시 상태."""

    STOPPED = "stopped"
    STARTING = "starting"
    RUNNING = "running"
    BACKOFF = "backoff"
    FAILED = "failed"


@dataclass(frozen=True)
class SupervisorTimings:
    """
    감시기의 시간 값.

    @param poll_seconds: 상태를 점검하는 간격
    @param startup_grace_seconds: 막 띄운 실행 단위가 응답하기를 기다려 주는 시간
    @param unhealthy_threshold: 연속으로 이만큼 응답이 없으면 다시 띄웁니다.
    @param stop_timeout_seconds: 끝내라고 요청한 뒤 강제로 끝내기까지 기다리는 시간
    """

    poll_seconds: float
    startup_grace_seconds: float
    unhealthy_threshold: int
    stop_timeout_seconds: float


@dataclass(frozen=True)
class UnitStatus:
    """
    실행 단위 하나의 현재 상태(조회용).

    @param unit_id: 실행 단위 식별자
    @param name: 실행 단위 이름
    @param state: 감시 상태
    @param pid: 프로세스 식별 값. 떠 있지 않으면 None
    @param restart_count: 감시기가 다시 띄운 횟수
    """

    unit_id: str
    name: str
    state: UnitState
    pid: int | None
    restart_count: int


class _UnitRuntime:
    """실행 단위 하나의 실행 중 상태."""

    def __init__(self, spec: ExecutionUnitSpec, policy: RestartPolicy) -> None:
        self.spec = spec
        self.state = UnitState.STOPPED
        self.process: ManagedProcess | None = None
        self.tracker = RestartTracker(policy)
        self.restart_count = 0
        # 이 실행 단위가 처음 응답했거나 더 기다릴 필요가 없어졌을 때 켜집니다.
        self.settled = asyncio.Event()


class ProcessSupervisor:
    """등록된 실행 단위를 감시하는 감시기."""

    def __init__(
        self,
        registry: UnitRegistry,
        launcher: ProcessLauncher,
        health_checker: HealthChecker,
        notifier: FailureNotifier,
        policy: RestartPolicy,
        timings: SupervisorTimings,
        *,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        """
        @param registry: 감시할 실행 단위의 등록부
        @param launcher: 프로세스를 띄우는 구현
        @param health_checker: 상태를 점검하는 구현
        @param notifier: 반복 실패를 알리는 구현
        @param policy: 재시작 정책
        @param timings: 감시 간격과 기다리는 시간
        @param clock: 단조 증가 시계. 테스트에서 바꿔 끼웁니다.
        """
        self._launcher = launcher
        self._health_checker = health_checker
        self._notifier = notifier
        self._timings = timings
        self._clock = clock
        self._mode = OperatingMode.NORMAL
        self._runtimes = [_UnitRuntime(spec, policy) for spec in registry.in_start_order()]

    def snapshot(self) -> list[UnitStatus]:
        """
        모든 실행 단위의 현재 상태를 돌려줍니다.

        @returns: 시작 순서대로의 상태 목록
        """
        statuses = []
        for runtime in self._runtimes:
            pid = runtime.process.pid if runtime.process is not None else None
            statuses.append(
                UnitStatus(
                    unit_id=runtime.spec.unit_id,
                    name=runtime.spec.name,
                    state=runtime.state,
                    pid=pid,
                    restart_count=runtime.restart_count,
                )
            )
        return statuses

    def set_mode(self, mode: OperatingMode) -> None:
        """
        운영 모드를 바꿉니다. 다음 점검 때 모드에 맞게 실행 단위를 띄우거나 내립니다.

        @param mode: 새 운영 모드
        """
        self._mode = mode

    async def run(self, stop_event: asyncio.Event) -> None:
        """
        멈추라는 신호가 올 때까지 실행 단위를 감시합니다. 끝날 때 모두 내립니다.

        @param stop_event: 켜지면 감시를 멈춥니다.
        """
        # 실행 단위마다 감시 작업을 하나씩 돌립니다. 앞 순서가 자리 잡은 뒤에 다음을 띄웁니다.
        tasks: list[asyncio.Task[None]] = []
        previous: _UnitRuntime | None = None
        for runtime in self._runtimes:
            task = asyncio.create_task(
                self._supervise(runtime, previous), name=f"watch-{runtime.spec.name}"
            )
            tasks.append(task)
            previous = runtime

        try:
            await stop_event.wait()
        finally:
            # 감시를 멈춘 뒤 시작의 반대 순서로 내립니다.
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            for runtime in reversed(self._runtimes):
                await self._stop_process(runtime)

    async def _supervise(self, runtime: _UnitRuntime, previous: _UnitRuntime | None) -> None:
        """실행 단위 하나를 끝없이 감시합니다."""
        # 앞 순서의 실행 단위를 기다리되, 그쪽이 뜨지 못해도 끝없이 막히지는 않습니다.
        if previous is not None:
            with contextlib.suppress(TimeoutError):
                async with asyncio.timeout(self._timings.startup_grace_seconds):
                    await previous.settled.wait()

        while True:
            # 띄우지 않을 조건이면 내려 두고 다음 점검을 기다립니다.
            if not runtime.spec.should_run(self._mode):
                await self._stop_process(runtime)
                runtime.settled.set()
                await asyncio.sleep(self._timings.poll_seconds)
                continue

            failure_reason = await self._run_once(runtime)
            await self._handle_failure(runtime, failure_reason)

    async def _run_once(self, runtime: _UnitRuntime) -> str | None:
        """
        실행 단위를 띄우고 멈추거나 응답이 없어질 때까지 지켜봅니다.

        @returns: 실패한 이유. 모드나 조건이 바뀌어 스스로 내린 경우는 None
        """
        spec = runtime.spec

        # 1) 프로세스를 띄웁니다.
        try:
            process = await self._launcher.start(spec)
        except OSError as error:
            return f"띄우지 못함({error.__class__.__name__})"

        runtime.process = process
        runtime.state = UnitState.STARTING
        started_at = self._clock()
        consecutive_unhealthy = 0
        logger.info("%s(%s) 시작, pid=%d", spec.name, spec.unit_id, process.pid)

        # 2) 끝나기를 기다리면서 주기적으로 상태를 점검합니다.
        exit_waiter = asyncio.ensure_future(process.wait())
        try:
            while True:
                done, _pending = await asyncio.wait(
                    {exit_waiter}, timeout=self._timings.poll_seconds
                )
                if done:
                    return f"프로세스 종료(코드 {exit_waiter.result()})"

                if not spec.should_run(self._mode):
                    return None

                if await self._health_checker.is_healthy(spec):
                    consecutive_unhealthy = 0
                    if runtime.state is not UnitState.RUNNING:
                        logger.info("%s(%s) 정상 응답", spec.name, spec.unit_id)
                    runtime.state = UnitState.RUNNING
                    runtime.settled.set()
                    continue

                # 막 띄운 실행 단위는 응답할 때까지 기다려 줍니다.
                is_starting = runtime.state is UnitState.STARTING
                within_grace = self._clock() - started_at < self._timings.startup_grace_seconds
                if is_starting and within_grace:
                    continue

                consecutive_unhealthy += 1
                if consecutive_unhealthy >= self._timings.unhealthy_threshold:
                    return "상태 점검에 응답 없음"
        finally:
            exit_waiter.cancel()
            await self._stop_process(runtime)

    async def _handle_failure(self, runtime: _UnitRuntime, failure_reason: str | None) -> None:
        """실패를 기록하고 정책에 따라 기다립니다."""
        if failure_reason is None:
            return

        spec = runtime.spec
        decision = runtime.tracker.record_failure(self._clock())
        # 뒤 순서의 실행 단위가 이 실패 때문에 끝없이 기다리지 않게 합니다.
        runtime.settled.set()

        if decision.gave_up:
            runtime.state = UnitState.FAILED
            await self._notifier.notify_repeated_failure(spec, decision.failure_count)
        else:
            runtime.state = UnitState.BACKOFF
            logger.warning(
                "%s(%s) 멈춤: %s. %.1f초 뒤 다시 띄웁니다.",
                spec.name,
                spec.unit_id,
                failure_reason,
                decision.delay_seconds,
            )

        await asyncio.sleep(decision.delay_seconds)
        runtime.restart_count += 1

    async def _stop_process(self, runtime: _UnitRuntime) -> None:
        """실행 단위의 프로세스를 내립니다. 먼저 요청하고, 듣지 않으면 강제로 끝냅니다."""
        process = runtime.process
        runtime.process = None
        runtime.state = UnitState.STOPPED
        if process is None or process.returncode is not None:
            return

        with contextlib.suppress(ProcessLookupError):
            process.terminate()
        try:
            async with asyncio.timeout(self._timings.stop_timeout_seconds):
                await process.wait()
        except TimeoutError:
            with contextlib.suppress(ProcessLookupError):
                process.kill()
            await process.wait()
