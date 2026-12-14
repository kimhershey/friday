"""
@file fakes.py
@description 작업 실행기 테스트의 준비물 — 가짜 프로세스, 실행기, 상태 점검, GPU 재기, 시계, 시험용 설정과 GGUF입니다.
@module scheduler.tests.fakes
"""

import asyncio
import struct
from typing import Any

from pydantic import SecretStr

from scheduler.gpu.ports import GpuMemory, GpuProbe, RunningProgramProbe
from scheduler.settings import SchedulerSettings
from scheduler.watch.ports import HealthChecker, ManagedProcess, ProcessLauncher
from scheduler.watch.registry import ExecutionUnitSpec
from shared.config.settings import (
    AlarmSettings,
    AppSettings,
    AutoScoreSettings,
    BackendEndpointSettings,
    BackupSettings,
    DatabaseServerSettings,
    DatabaseSettings,
    EngineLinkSettings,
    FeedbackSettings,
    GpuSettings,
    InferenceServerSettings,
    JobQueueSettings,
    LoggingSettings,
    ScheduleClockSettings,
    SchedulerAgentLinkSettings,
    SpeechLinkSettings,
    SpeechServerSettings,
    StartupSettings,
    StorageSettings,
    SttEngineSettings,
    TtsEngineSettings,
    WakeSettings,
    WatchSettings,
    WebEndpointSettings,
)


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


def build_scheduler_settings(**overrides: Any) -> SchedulerSettings:
    """
    환경변수와 .env를 읽지 않는 시험용 작업 실행기 설정을 만듭니다.

    @param overrides: 바꿔 넣을 설정 묶음(이름은 SchedulerSettings의 항목)
    """
    values: dict[str, Any] = {
        "app": AppSettings(_env_file=None),
        "logging": LoggingSettings(_env_file=None),
        "watch": WatchSettings(_env_file=None),
        "web_endpoint": WebEndpointSettings(_env_file=None),
        "backend_endpoint": BackendEndpointSettings(_env_file=None),
        "database": DatabaseSettings(password=SecretStr("test-only"), _env_file=None),
        "storage": StorageSettings(_env_file=None),
        "jobs": JobQueueSettings(_env_file=None),
        "schedules": ScheduleClockSettings(_env_file=None),
        "alarm": AlarmSettings(_env_file=None),
        "wake": WakeSettings(_env_file=None),
        "agent_link": SchedulerAgentLinkSettings(token="s" * 43, port=0, _env_file=None),
        "inference_server": InferenceServerSettings(_env_file=None),
        "engine_link": EngineLinkSettings(_env_file=None),
        "gpu": GpuSettings(_env_file=None),
        # 시험에서는 음성 서버를 띄우지 않습니다. 띄우는 시험은 따로 켭니다.
        "speech_servers": SpeechServerSettings(
            stt_enabled=False, tts_enabled=False, _env_file=None
        ),
        "speech_link": SpeechLinkSettings(_env_file=None),
        "stt": SttEngineSettings(_env_file=None),
        "tts": TtsEngineSettings(_env_file=None),
        "feedback": FeedbackSettings(_env_file=None),
        "auto_score": AutoScoreSettings(_env_file=None),
        "backup": BackupSettings(_env_file=None),
        "startup": StartupSettings(_env_file=None),
        # 시험에서는 내장 DB를 띄우지 않습니다.
        "database_server": DatabaseServerSettings(enabled=False, _env_file=None),
    }
    values.update(overrides)
    return SchedulerSettings(**values)


def _gguf_string(text: str) -> bytes:
    encoded = text.encode()
    return struct.pack("<Q", len(encoded)) + encoded


def _gguf_value(value: Any) -> bytes:
    """값 하나를 GGUF의 종류 번호와 함께 바이트로 만듭니다."""
    if isinstance(value, bool):
        return struct.pack("<I?", 7, value)
    if isinstance(value, int):
        return struct.pack("<II", 4, value)
    if isinstance(value, float):
        return struct.pack("<If", 6, value)
    if isinstance(value, str):
        return struct.pack("<I", 8) + _gguf_string(value)
    if isinstance(value, list) and all(isinstance(item, str) for item in value):
        items = b"".join(_gguf_string(item) for item in value)
        return struct.pack("<IIQ", 9, 8, len(value)) + items
    if isinstance(value, list):
        items = b"".join(struct.pack("<i", item) for item in value)
        return struct.pack("<IIQ", 9, 5, len(value)) + items
    raise TypeError(f"시험용 GGUF에 넣을 수 없는 값입니다: {type(value).__name__}")


def build_gguf(metadata: dict[str, Any], *, version: int = 3, tail: bytes = b"") -> bytes:
    """
    시험용 GGUF 파일의 바이트를 만듭니다.

    @param metadata: 머리에 넣을 키와 값(글, 정수, 실수, 참거짓, 글이나 정수의 목록)
    @param version: GGUF 형식의 버전
    @param tail: 머리 뒤에 붙일 바이트(텐서 자리)
    """
    body = b"".join(_gguf_string(key) + _gguf_value(value) for key, value in metadata.items())
    return b"GGUF" + struct.pack("<IQQ", version, 0, len(metadata)) + body + tail


class RecordingUnitNotifier:
    """거듭 멈췄다고 알려 온 실행 단위의 이름과 횟수를 적어 두는 가짜(PW-07)."""

    def __init__(self) -> None:
        self.notified: list[tuple[str, int]] = []

    async def notify_unit(self, unit_name: str, failure_count: int) -> None:
        self.notified.append((unit_name, failure_count))


class FakeProgramProbe(RunningProgramProbe):
    """테스트가 정해 준 프로그램이 켜져 있다고 답하는 가짜 탐침."""

    def __init__(self, names: set[str] | None = None) -> None:
        self.names: set[str] | None = names if names is not None else set()

    async def list_names(self) -> frozenset[str] | None:
        if self.names is None:
            return None
        return frozenset(self.names)
