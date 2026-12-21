"""
@file speech_servers.py
@description GPU 관리자(SCH-GPU-02) — 운영 모드에 맞게 음성 인식 서버(EU-06)와 음성 합성 서버(EU-07)를 올리고 내리고 지켜봅니다.
@module scheduler.gpu.speech_servers

음성 서버의 모델은 그 서버의 설정에서 정하고(`FRIDAY_STT_*`, `FRIDAY_TTS_*`), 여기서는 띄울지 말지만 정합니다.
GPU를 쓰는 서버는 최소 모드에서 내립니다. 최소 모드는 GPU에 아무것도 올리지 않기 때문입니다.
서버가 GPU에서 쓰는 메모리는 자리의 예산에서 미리 떼어 둡니다(`GpuSettings.speech_reserved_mb`).
"""

import asyncio
import contextlib
import logging
import sys
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass

from scheduler.gpu.manager import ServerState
from scheduler.gpu.mode import ModeReader
from scheduler.watch.ports import (
    HealthChecker,
    ManagedProcess,
    ProcessLauncher,
    UnitFailureNotifier,
)
from scheduler.watch.process_control import stop_process
from scheduler.watch.registry import ExecutionUnitSpec
from scheduler.watch.restart_policy import RestartPolicy, RestartTracker
from shared.config.paths import PROJECT_ROOT
from shared.config.settings import (
    SpeechLinkSettings,
    SpeechServerSettings,
    SttEngineSettings,
    TtsEngineSettings,
)
from shared.domain.operating_mode import OperatingMode
from shared.protocol.speech_link import SPEECH_HEALTH_PATH

logger = logging.getLogger(__name__)

_UNHEALTHY_THRESHOLD = 3


@dataclass(frozen=True)
class SpeechServer:
    """
    띄워 둘 음성 서버 하나의 선언.

    @param spec: 실행 방법과 상태 확인 주소
    @param uses_gpu: GPU에 모델을 올리는지. 올리면 최소 모드에서 내립니다.
    """

    spec: ExecutionUnitSpec
    uses_gpu: bool


@dataclass
class _Running:
    """띄워 둔 서버 하나의 실행 상태."""

    process: ManagedProcess
    started_at: float
    state: ServerState = ServerState.LOADING
    unhealthy_count: int = 0


@dataclass
class _History:
    """서버 하나의 실패 기록과 다음에 다시 띄울 수 있는 때."""

    tracker: RestartTracker
    retry_at: float = 0.0


def _module_spec(unit_id: str, name: str, module: str, base_url: str) -> ExecutionUnitSpec:
    """지금 실행 중인 Python으로 모듈을 띄우는 실행 방법을 만듭니다. 셸을 거치지 않습니다."""
    return ExecutionUnitSpec(
        unit_id=unit_id,
        name=name,
        command=(sys.executable, "-m", module),
        working_dir=PROJECT_ROOT,
        start_order=0,
        health_url=f"{base_url}{SPEECH_HEALTH_PATH}",
    )


def build_speech_servers(
    servers: SpeechServerSettings,
    link: SpeechLinkSettings,
    stt: SttEngineSettings,
    tts: TtsEngineSettings,
) -> tuple[SpeechServer, ...]:
    """
    설정에서 작업 실행기가 띄울 음성 서버를 정합니다.

    @param servers: 띄울지 말지의 설정
    @param link: 음성 서버의 주소와 포트(IF-07)
    @param stt: 음성 인식 서버의 설정. GPU를 쓰는지 볼 때만 씁니다.
    @param tts: 음성 합성 서버의 설정. CosyVoice가 설정됐는지, 내장 음성이나 Windows 음성으로 말하는지 볼 때만 씁니다.
    @returns: 띄울 서버의 선언. 모두 꺼 두었으면 빈 묶음
    """
    declared: list[SpeechServer] = []
    if servers.stt_enabled:
        spec = _module_spec("EU-06", "stt", "engines.stt", link.stt_base_url)
        declared.append(SpeechServer(spec=spec, uses_gpu=stt.may_use_gpu))

    # 음성 합성은 CosyVoice의 위치가 적혀 있거나, 내장 음성의 모델이 있거나, Windows에서 Windows 음성으로
    # 대신할 때만 띄웁니다. 어느 것도 아닌데 띄우면 실패만 되풀이합니다.
    if servers.tts_enabled and not tts.can_speak:
        logger.warning(
            "CosyVoice가 설정되지 않았고 내장 음성의 모델도 없어 음성 합성 서버를 띄우지 않습니다 "
            "(FRIDAY_TTS_COSYVOICE_PYTHON, FRIDAY_TTS_COSYVOICE_REPO_DIR, FRIDAY_TTS_BUILTIN_MODEL_DIR)"
        )
    if servers.tts_enabled and tts.uses_builtin_voice:
        logger.info("내장 음성(%s)으로 말합니다", tts.builtin_speaker)
    if servers.tts_enabled and tts.uses_windows_voice:
        logger.warning(
            "CosyVoice가 설정되지 않았고 내장 음성의 모델도 없어 Windows 음성으로 대신 말합니다 "
            "(FRIDAY_TTS_COSYVOICE_PYTHON, FRIDAY_TTS_COSYVOICE_REPO_DIR, FRIDAY_TTS_BUILTIN_MODEL_DIR)"
        )
    if servers.tts_enabled and tts.can_speak:
        spec = _module_spec("EU-07", "tts", "engines.tts", link.tts_base_url)
        # CosyVoice는 GPU가 있으면 GPU에 올립니다. 내장 음성과 Windows 음성은 GPU를 쓰지 않아 최소 모드에서도 둡니다.
        declared.append(SpeechServer(spec=spec, uses_gpu=tts.is_configured))
    return tuple(declared)


class SpeechServerManager:
    """
    음성 서버의 관리자.

    @param servers: 띄워 둘 서버의 선언
    @param launcher: 프로세스를 띄우는 구현
    @param health_checker: 서버가 준비됐는지 확인하는 구현
    @param mode_reader: 지금의 운영 모드를 읽는 함수
    @param policy: 다시 띄우는 간격의 정책
    @param settings: 준비를 기다리는 시간과 살피는 간격
    @param stop_timeout_seconds: 내릴 때 기다리는 시간
    @param clock: 단조 증가 시계
    @param notifier: 같은 서버가 거듭 멈추면 사용자에게 알리는 쪽(PW-07). 비우면 로그에만 남깁니다.
    """

    def __init__(
        self,
        *,
        servers: Sequence[SpeechServer],
        launcher: ProcessLauncher,
        health_checker: HealthChecker,
        mode_reader: ModeReader,
        policy: RestartPolicy,
        settings: SpeechServerSettings,
        stop_timeout_seconds: float,
        clock: Callable[[], float] = time.monotonic,
        notifier: UnitFailureNotifier | None = None,
    ) -> None:
        self._servers = {server.spec.name: server for server in servers}
        self._notifier = notifier
        self._launcher = launcher
        self._health_checker = health_checker
        self._mode_reader = mode_reader
        self._policy = policy
        self._settings = settings
        self._stop_timeout_seconds = stop_timeout_seconds
        self._clock = clock
        self._running: dict[str, _Running] = {}
        self._history: dict[str, _History] = {}

    @property
    def names(self) -> tuple[str, ...]:
        """띄우기로 정해 둔 서버의 이름."""
        return tuple(self._servers)

    def states(self) -> dict[str, ServerState]:
        """띄워 둔 서버의 이름과 상태."""
        return {name: running.state for name, running in self._running.items()}

    async def run(self, stop_event: asyncio.Event) -> None:
        """
        멈추라는 신호가 올 때까지 운영 모드와 서버를 맞춥니다. 끝날 때 모두 내립니다.

        @param stop_event: 켜지면 멈춥니다.
        """
        try:
            # 띄울 서버가 없으면 살필 것도 없습니다.
            while self._servers and not stop_event.is_set():
                try:
                    await self.reconcile()
                except Exception:
                    logger.exception("음성 서버를 맞추다 오류가 났습니다")
                with contextlib.suppress(TimeoutError):
                    async with asyncio.timeout(self._settings.reconcile_seconds):
                        await stop_event.wait()
            await stop_event.wait()
        finally:
            await self.stop_all()

    async def reconcile(self) -> None:
        """운영 모드를 읽어 띄워 둔 서버를 한 번 맞춥니다."""
        mode = await self._mode_reader()
        wanted = {name for name, server in self._servers.items() if _is_wanted(server, mode)}

        # 1) 이 모드에서 두지 않는 서버를 먼저 내려 GPU 메모리를 비웁니다.
        for name in list(self._running):
            if name not in wanted:
                await self._stop(name)

        # 2) 띄워 둔 서버가 살아 있고 준비됐는지 봅니다.
        for name in list(self._running):
            await self._check(name)

        # 3) 없는 서버를 띄웁니다. 방금 실패한 서버는 정해진 시간 뒤에 다시 띄웁니다.
        for name in sorted(wanted):
            if name not in self._running:
                await self._start_if_due(name)

    async def stop_all(self) -> None:
        """띄워 둔 서버를 모두 내립니다."""
        for name in list(self._running):
            await self._stop(name)

    async def _start_if_due(self, name: str) -> None:
        """서버를 띄웁니다. 방금 실패했으면 정해진 시간이 지난 뒤에만 띄웁니다."""
        history = self._history.setdefault(name, _History(RestartTracker(self._policy)))
        if self._clock() < history.retry_at:
            return

        try:
            process = await self._launcher.start(self._servers[name].spec)
        except OSError:
            await self._record_failure(name, "띄우지 못함")
            return

        self._running[name] = _Running(process=process, started_at=self._clock())
        logger.info("음성 서버 시작: %s, pid=%d", name, process.pid)

    async def _check(self, name: str) -> None:
        """띄워 둔 서버 하나가 살아 있고 준비됐는지 봅니다."""
        running = self._running[name]

        # 프로세스가 끝났으면 실패로 적고 다음에 다시 띄웁니다. 모델을 올리지 못한 서버는 스스로 끝납니다.
        if running.process.returncode is not None:
            del self._running[name]
            await self._record_failure(name, f"프로세스 종료(코드 {running.process.returncode})")
            return

        if await self._health_checker.is_healthy(self._servers[name].spec):
            if running.state is not ServerState.READY:
                logger.info("음성 서버 준비됨: %s", name)
            running.state = ServerState.READY
            running.unhealthy_count = 0
            return

        # 모델을 내려받고 올리는 동안에는 정해진 시간까지 기다려 줍니다.
        if running.state is ServerState.LOADING:
            if self._clock() - running.started_at < self._settings.load_timeout_seconds:
                return
            await self._stop(name)
            await self._record_failure(name, "모델을 올리다 시간이 다 됨")
            return

        running.unhealthy_count += 1
        if running.unhealthy_count >= _UNHEALTHY_THRESHOLD:
            await self._stop(name)
            await self._record_failure(name, "상태 점검에 응답 없음")

    async def _stop(self, name: str) -> None:
        """서버를 내립니다."""
        running = self._running.pop(name, None)
        if running is None:
            return
        await stop_process(running.process, timeout_seconds=self._stop_timeout_seconds)
        logger.info("음성 서버 내림: %s", name)

    async def _record_failure(self, name: str, reason: str) -> None:
        """실패를 적고 다음에 다시 띄울 수 있는 때를 정합니다. 거듭 실패했으면 사용자에게 알립니다(PW-07)."""
        history = self._history.setdefault(name, _History(RestartTracker(self._policy)))
        decision = history.tracker.record_failure(self._clock())
        history.retry_at = self._clock() + decision.delay_seconds
        log = logger.error if decision.gave_up else logger.warning
        log(
            "음성 서버 멈춤: %s, %s. %.0f초 뒤 다시 띄웁니다.",
            name,
            reason,
            decision.delay_seconds,
        )
        if decision.gave_up and self._notifier is not None:
            await self._notifier.notify_unit(name, decision.failure_count)


def _is_wanted(server: SpeechServer, mode: OperatingMode) -> bool:
    """이 운영 모드에서 띄워 둘 서버인지. GPU를 쓰는 서버는 최소 모드에서 두지 않습니다."""
    if mode is OperatingMode.MINIMAL:
        return not server.uses_gpu
    return True
