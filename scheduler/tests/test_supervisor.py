"""
@file test_supervisor.py
@description 프로세스 감시기(SCH-WATCH-02)가 띄우고, 다시 띄우고, 알리고, 내리는지 확인합니다.
@module scheduler.tests.test_supervisor
"""

import asyncio
import contextlib
import os
import signal
import sys
from collections.abc import AsyncIterator, Callable
from pathlib import Path

from scheduler.modes import OperatingMode
from scheduler.watch.adapters import AsyncioProcessLauncher
from scheduler.watch.ports import FailureNotifier, HealthChecker, ManagedProcess, ProcessLauncher
from scheduler.watch.registry import ExecutionUnitSpec, ModeAction, UnitRegistry
from scheduler.watch.restart_policy import RestartPolicy
from scheduler.watch.supervisor import ProcessSupervisor, SupervisorTimings, UnitState

_TIMINGS = SupervisorTimings(
    poll_seconds=0.01,
    startup_grace_seconds=0.2,
    unhealthy_threshold=2,
    stop_timeout_seconds=1.0,
)
_POLICY = RestartPolicy(
    min_delay_seconds=0.01,
    max_delay_seconds=0.02,
    max_failures=3,
    failure_window_seconds=0.3,
)


class _FakeProcess(ManagedProcess):
    """테스트가 마음대로 끝낼 수 있는 가짜 프로세스."""

    def __init__(self, pid: int) -> None:
        self._pid = pid
        self._returncode: int | None = None
        self._exited = asyncio.Event()
        self.terminated = False

    @property
    def pid(self) -> int:
        return self._pid

    @property
    def returncode(self) -> int | None:
        return self._returncode

    async def wait(self) -> int:
        await self._exited.wait()
        assert self._returncode is not None
        return self._returncode

    def exit(self, code: int) -> None:
        self._returncode = code
        self._exited.set()

    def terminate(self) -> None:
        self.terminated = True
        self.exit(-15)

    def kill(self) -> None:
        self.exit(-9)


class _FakeLauncher(ProcessLauncher):
    """띄운 순서와 프로세스를 기억하는 가짜 실행기."""

    def __init__(self) -> None:
        self.started: list[tuple[str, _FakeProcess]] = []
        self.fail_to_start: set[str] = set()

    async def start(self, spec: ExecutionUnitSpec) -> ManagedProcess:
        if spec.name in self.fail_to_start:
            raise FileNotFoundError(spec.command[0])
        process = _FakeProcess(pid=1000 + len(self.started))
        self.started.append((spec.name, process))
        return process

    def processes_of(self, name: str) -> list[_FakeProcess]:
        return [process for started_name, process in self.started if started_name == name]


class _FakeHealthChecker(HealthChecker):
    def __init__(self) -> None:
        self.unhealthy: set[str] = set()

    async def is_healthy(self, spec: ExecutionUnitSpec) -> bool:
        return spec.name not in self.unhealthy


class _RecordingNotifier(FailureNotifier):
    def __init__(self) -> None:
        self.notified: list[tuple[str, int]] = []

    async def notify_repeated_failure(self, spec: ExecutionUnitSpec, failure_count: int) -> None:
        self.notified.append((spec.name, failure_count))


def _spec(name: str, start_order: int, **overrides: object) -> ExecutionUnitSpec:
    return ExecutionUnitSpec(
        unit_id=f"EU-{start_order}",
        name=name,
        command=("run", name),
        working_dir=Path(),
        start_order=start_order,
        **overrides,  # type: ignore[arg-type]
    )


async def _until(condition: Callable[[], bool], timeout_seconds: float = 2.0) -> None:
    """조건이 참이 될 때까지 짧게 기다립니다. 시간 안에 안 되면 테스트가 실패합니다."""
    async with asyncio.timeout(timeout_seconds):
        while not condition():
            await asyncio.sleep(0.005)


class _Harness:
    """감시기와 가짜 준비물을 한데 묶은 테스트 도구."""

    def __init__(self, *specs: ExecutionUnitSpec) -> None:
        registry = UnitRegistry()
        for spec in specs:
            registry.register(spec)
        self.launcher = _FakeLauncher()
        self.health = _FakeHealthChecker()
        self.notifier = _RecordingNotifier()
        self.supervisor = ProcessSupervisor(
            registry, self.launcher, self.health, self.notifier, _POLICY, _TIMINGS
        )
        self.stop_event = asyncio.Event()

    def state_of(self, name: str) -> UnitState:
        return next(s.state for s in self.supervisor.snapshot() if s.name == name)

    @contextlib.asynccontextmanager
    async def running(self) -> AsyncIterator[None]:
        task = asyncio.create_task(self.supervisor.run(self.stop_event))
        try:
            yield
        finally:
            self.stop_event.set()
            await task


async def test_units_start_in_order_and_become_running() -> None:
    harness = _Harness(_spec("agent", 30), _spec("backend", 10), _spec("web", 20))

    async with harness.running():
        await _until(
            lambda: all(s.state is UnitState.RUNNING for s in harness.supervisor.snapshot())
        )

        assert [name for name, _process in harness.launcher.started] == ["backend", "web", "agent"]

    # 멈추면 모든 프로세스를 내립니다.
    assert all(process.terminated for _name, process in harness.launcher.started)
    assert all(s.state is UnitState.STOPPED for s in harness.supervisor.snapshot())


async def test_killed_process_is_restarted() -> None:
    harness = _Harness(_spec("backend", 10))

    async with harness.running():
        await _until(lambda: harness.state_of("backend") is UnitState.RUNNING)
        first = harness.launcher.processes_of("backend")[0]

        first.exit(-9)

        await _until(lambda: len(harness.launcher.processes_of("backend")) == 2)
        await _until(lambda: harness.state_of("backend") is UnitState.RUNNING)
        status = harness.supervisor.snapshot()[0]
        assert status.restart_count == 1
        assert status.pid != first.pid

    assert harness.notifier.notified == []


async def test_unresponsive_process_is_replaced() -> None:
    harness = _Harness(_spec("web", 20))

    async with harness.running():
        await _until(lambda: harness.state_of("web") is UnitState.RUNNING)
        first = harness.launcher.processes_of("web")[0]

        # 프로세스는 살아 있지만 상태 점검에 답하지 않는 상황.
        harness.health.unhealthy.add("web")
        await _until(lambda: first.terminated)
        harness.health.unhealthy.clear()

        await _until(lambda: len(harness.launcher.processes_of("web")) >= 2)
        await _until(lambda: harness.state_of("web") is UnitState.RUNNING)


async def test_repeated_failure_notifies_user_and_keeps_trying() -> None:
    harness = _Harness(_spec("backend", 10))
    harness.launcher.fail_to_start.add("backend")

    async with harness.running():
        await _until(lambda: len(harness.notifier.notified) == 1)
        assert harness.notifier.notified == [("backend", 3)]
        assert harness.state_of("backend") is UnitState.FAILED

        # 쉬는 시간이 지나면 다시 시도합니다. 원인이 풀리면 정상으로 돌아옵니다.
        harness.launcher.fail_to_start.clear()
        await _until(lambda: harness.state_of("backend") is UnitState.RUNNING)


async def test_failing_unit_does_not_block_later_units() -> None:
    harness = _Harness(_spec("backend", 10), _spec("web", 20))
    harness.launcher.fail_to_start.add("backend")

    async with harness.running():
        await _until(lambda: harness.state_of("web") is UnitState.RUNNING)


async def test_mode_change_stops_and_restarts_unit() -> None:
    spec = _spec("gesture", 40, mode_actions={OperatingMode.MINIMAL: ModeAction.STOP})
    harness = _Harness(spec)

    async with harness.running():
        await _until(lambda: harness.state_of("gesture") is UnitState.RUNNING)
        first = harness.launcher.processes_of("gesture")[0]

        harness.supervisor.set_mode(OperatingMode.MINIMAL)
        await _until(lambda: first.terminated)
        await _until(lambda: harness.state_of("gesture") is UnitState.STOPPED)

        harness.supervisor.set_mode(OperatingMode.NORMAL)
        await _until(lambda: harness.state_of("gesture") is UnitState.RUNNING)

    # 모드에 따라 내린 것은 실패로 세지 않습니다.
    assert harness.notifier.notified == []
    assert harness.supervisor.snapshot()[0].restart_count == 0


async def test_disabled_unit_is_never_started() -> None:
    harness = _Harness(_spec("optional", 40, is_enabled=lambda: False))

    async with harness.running():
        await asyncio.sleep(0.05)

    assert harness.launcher.started == []


async def test_real_process_is_restarted_after_kill() -> None:
    """실제 자식 프로세스를 강제로 끝내도 다시 뜨는지 확인합니다(PW-07)."""
    spec = ExecutionUnitSpec(
        unit_id="EU-99",
        name="sleeper",
        command=(sys.executable, "-c", "import time; time.sleep(60)"),
        working_dir=Path.cwd(),
        start_order=10,
    )
    registry = UnitRegistry()
    registry.register(spec)
    supervisor = ProcessSupervisor(
        registry,
        AsyncioProcessLauncher(),
        _FakeHealthChecker(),
        _RecordingNotifier(),
        _POLICY,
        _TIMINGS,
    )
    stop_event = asyncio.Event()
    task = asyncio.create_task(supervisor.run(stop_event))

    def running_pid() -> int | None:
        status = supervisor.snapshot()[0]
        return status.pid if status.state is UnitState.RUNNING else None

    try:
        await _until(lambda: running_pid() is not None, timeout_seconds=10.0)
        first_pid = running_pid()
        assert first_pid is not None

        _kill(first_pid)

        await _until(lambda: running_pid() not in {None, first_pid}, timeout_seconds=10.0)
        assert supervisor.snapshot()[0].restart_count == 1
    finally:
        stop_event.set()
        await task

    assert supervisor.snapshot()[0].pid is None


def _kill(pid: int) -> None:
    """운영체제에 맞는 방법으로 프로세스를 강제로 끝냅니다."""
    kill_signal = signal.SIGTERM if sys.platform == "win32" else signal.SIGKILL
    os.kill(pid, kill_signal)
