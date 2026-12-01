"""
@file fakes.py
@description 작업 실행기 테스트의 준비물 — 가짜 프로세스, 실행기, 상태 점검, GPU 재기, 시계입니다.
@module scheduler.tests.fakes
"""

import asyncio

from scheduler.gpu.ports import GpuMemory, GpuProbe
from scheduler.watch.ports import HealthChecker, ManagedProcess, ProcessLauncher
from scheduler.watch.registry import ExecutionUnitSpec


class FakeProcess(ManagedProcess):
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
        """프로세스가 스스로 끝난 것처럼 만듭니다."""
        self._returncode = code
        self._exited.set()

    def terminate(self) -> None:
        self.terminated = True
        self.exit(-15)

    def kill(self) -> None:
        self.exit(-9)


class FakeLauncher(ProcessLauncher):
    """띄운 실행 방법과 프로세스를 기억하는 가짜 실행기."""

    def __init__(self) -> None:
        self.started: list[tuple[ExecutionUnitSpec, FakeProcess]] = []
        self.fail_to_start: set[str] = set()

    async def start(self, spec: ExecutionUnitSpec) -> ManagedProcess:
        if spec.name in self.fail_to_start:
            raise FileNotFoundError(spec.command[0])
        process = FakeProcess(pid=1000 + len(self.started))
        self.started.append((spec, process))
        return process

    def specs_of(self, name: str) -> list[ExecutionUnitSpec]:
        """이름이 같은 실행 단위를 띄운 순서대로 내줍니다."""
        return [spec for spec, _process in self.started if spec.name == name]

    def processes_of(self, name: str) -> list[FakeProcess]:
        """이름이 같은 실행 단위의 프로세스를 띄운 순서대로 내줍니다."""
        return [process for spec, process in self.started if spec.name == name]

    def alive(self) -> list[str]:
        """아직 돌고 있는 실행 단위의 이름."""
        return [spec.name for spec, process in self.started if process.returncode is None]


class FakeHealthChecker(HealthChecker):
    """이름으로 응답 여부를 정하는 가짜 상태 점검."""

    def __init__(self) -> None:
        self.unhealthy: set[str] = set()

    async def is_healthy(self, spec: ExecutionUnitSpec) -> bool:
        return spec.name not in self.unhealthy


class FakeGpuProbe(GpuProbe):
    """정해 둔 값을 차례로 내주는 가짜 GPU 재기."""

    def __init__(self, readings: list[GpuMemory | None] | None = None) -> None:
        self.readings = list(readings or [])

    async def read(self) -> GpuMemory | None:
        if not self.readings:
            return None
        return self.readings.pop(0)


class ManualClock:
    """테스트가 손으로 돌리는 시계."""

    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        """시계를 앞으로 돌립니다."""
        self.now += seconds
