"""
@file assembly.py
@description 작업 실행기 — 본체(EU-04)의 부분들(프로세스 감시, GPU 관리자, 음성 서버 관리자, 작업 큐, 자동 점수 살피기, 자동 백업 살피기, 예약 시계, PC 깨우기)을 설정으로 조립하고 함께 돌립니다.
@module scheduler.assembly

세 부분은 같은 프로세스 안에서 돌지만 서로를 부르지 않습니다. 예외는 하나로, 모델 가져오기의
시험 적재가 GPU 관리자에게 GPU를 잠깐 빌립니다. 어느 부분이든 예상하지 못한 오류로 멈추면
나머지도 차례로 내리고 끝냅니다. 본체를 다시 띄우는 일은 Windows 서비스(EU-05)의 몫입니다.
"""

import asyncio
import logging
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass

from sqlalchemy.ext.asyncio import AsyncEngine

from scheduler.gpu.adapters import NvidiaSmiProbe
from scheduler.gpu.manager import InferenceServerManager
from scheduler.gpu.mode import build_mode_reader
from scheduler.gpu.monitor import GpuMemoryMonitor
from scheduler.gpu.program_probe import PsutilProgramProbe
from scheduler.gpu.speech_servers import SpeechServerManager, build_speech_servers
from scheduler.gpu.yield_watch import YieldWatcher
from scheduler.jobs.auto_score.handler import JUDGE_SLOT, AutoScoreHandler
from scheduler.jobs.auto_score.planner import AutoScorePlanner
from scheduler.jobs.backup.handler import BackupHandler
from scheduler.jobs.backup.planner import BackupPlanner
from scheduler.jobs.dataset_export.handler import DatasetExportHandler
from scheduler.jobs.model_eval.handler import ModelEvalHandler
from scheduler.jobs.model_import.download import HttpModelDownloader
from scheduler.jobs.model_import.handler import ModelImportHandler
from scheduler.jobs.model_import.trial import EngineChatTrial
from scheduler.jobs.runner import JobRunner
from scheduler.jobs.trial_engine import trial_engine_factory
from scheduler.link.agent_server import AgentLinkServer
from scheduler.power.wake_keeper import WakeKeeper
from scheduler.power.windows_wake import build_awake_lock, build_wake_timer
from scheduler.settings import SchedulerSettings
from scheduler.timing.clock import ScheduleClock
from scheduler.timing.ringer import AlarmRinger
from scheduler.watch.adapters import AsyncioProcessLauncher, HttpHealthChecker
from scheduler.watch.process_tether import build_process_tether
from scheduler.watch.restart_policy import RestartPolicy
from scheduler.watch.screen_tokens import new_screen_tokens
from scheduler.watch.supervisor import ProcessSupervisor, SupervisorTimings
from scheduler.watch.trouble import UserFailureNotifier
from scheduler.watch.units import build_default_registry
from scheduler.watch.windows_dialog import build_trouble_dialog
from shared.backup.postgres_dumper import PostgresDumper
from shared.config.settings import speech_gpu_reserve_mb
from shared.db.engine import create_engine, create_session_factory
from shared.storage.local_file_storage import LocalFileStorage

logger = logging.getLogger(__name__)

# 멈추라는 신호가 올 때까지 도는 부분 하나.
PartRunner = Callable[[asyncio.Event], Awaitable[None]]


@dataclass(frozen=True)
class SchedulerParts:
    """
    조립한 작업 실행기 본체.

    @param supervisor: 프로세스 감시(SCH-WATCH)
    @param gpu_manager: GPU 관리자(SCH-GPU)
    @param speech_servers: 음성 인식 서버와 음성 합성 서버를 올리고 내리는 관리자(SCH-GPU)
    @param gpu_monitor: GPU 메모리를 재서 백엔드에 알리는 감시기(SCH-GPU)
    @param yield_watcher: 양보할 프로그램을 살펴 운영 모드를 바꾸는 감시기(SCH-GPU)
    @param job_runner: 작업 큐(SCH-QUEUE)
    @param auto_score_planner: 쉬는 시간에 자동 점수 작업을 넣는 일(SCH-JOBS, TR-10)
    @param backup_planner: 때가 되면 백업 작업을 넣는 일(SCH-JOBS, NF-19)
    @param schedule_clock: 예약 시계(SCH-TIME)
    @param alarm_ringer: 알람 울리기(SCH-TIME)
    @param wake_keeper: PC를 깨우고 깨워 두기(SCH-PWR)
    @param agent_link: 호스트 에이전트의 연결을 받는 서버(IF-08)
    @param health_checker: 상태 점검에 쓰는 HTTP 연결
    @param database_engine: PostgreSQL 접속
    """

    supervisor: ProcessSupervisor
    gpu_manager: InferenceServerManager
    speech_servers: SpeechServerManager
    gpu_monitor: GpuMemoryMonitor
    yield_watcher: YieldWatcher
    job_runner: JobRunner
    auto_score_planner: AutoScorePlanner
    backup_planner: BackupPlanner
    schedule_clock: ScheduleClock
    alarm_ringer: AlarmRinger
    wake_keeper: WakeKeeper
    agent_link: AgentLinkServer
    health_checker: HttpHealthChecker
    database_engine: AsyncEngine

    async def run(self, stop_event: asyncio.Event) -> None:
        """
        모든 부분을 함께 돌립니다. 멈추라는 신호가 오면 모두 내린 뒤 돌아옵니다.

        @param stop_event: 켜지면 멈춥니다.
        """
        await run_parts(
            [
                ("프로세스 감시", self.supervisor.run),
                ("GPU 관리자", self.gpu_manager.run),
                ("음성 서버 관리자", self.speech_servers.run),
                ("GPU 메모리 감시", self.gpu_monitor.run),
                ("양보할 프로그램 살피기", self.yield_watcher.run),
                ("작업 큐", self.job_runner.run),
                ("자동 점수 살피기", self.auto_score_planner.run),
                ("자동 백업 살피기", self.backup_planner.run),
                ("예약 시계", self.schedule_clock.run),
                ("알람 울리기", self.alarm_ringer.run),
                ("PC 깨우기", self.wake_keeper.run),
                ("호스트 에이전트 연결", self.agent_link.run),
            ],
            stop_event,
        )

    async def aclose(self) -> None:
        """HTTP 연결과 DB 접속을 닫습니다."""
        await self.health_checker.aclose()
        await self.database_engine.dispose()


async def _run_part(name: str, part: PartRunner, stop_event: asyncio.Event) -> None:
    """부분 하나를 돌리고, 예상하지 못한 오류로 멈추면 나머지도 멈추게 합니다."""
    try:
        await part(stop_event)
    except Exception:
        logger.exception("%s가 멈췄습니다. 작업 실행기를 내립니다", name)
        stop_event.set()


async def run_parts(parts: Sequence[tuple[str, PartRunner]], stop_event: asyncio.Event) -> None:
    """
    여러 부분을 함께 돌립니다. 하나가 오류로 멈추면 나머지도 멈추라는 신호를 받습니다.

    @param parts: 이름과, 멈추라는 신호가 올 때까지 도는 함수
    @param stop_event: 켜지면 멈춥니다.
    """
    await asyncio.gather(*(_run_part(name, part, stop_event) for name, part in parts))


def build_scheduler_parts(settings: SchedulerSettings) -> SchedulerParts:
    """
    설정으로 작업 실행기 본체를 조립합니다. 아무것도 띄우지 않고 DB에도 아직 닿지 않습니다.

    @param settings: 검증된 작업 실행기 설정
    @returns 조립한 본체
    @raises UnitCommandError 실행 단위의 기본 실행 방법을 정하지 못했을 때
    """
    watch = settings.watch
    # 작업 실행기가 강제로 끝나도 띄운 웹·백엔드·추론 서버가 포트를 쥔 채 남지 않게 묶습니다.
    launcher = AsyncioProcessLauncher(build_process_tether())
    health_checker = HttpHealthChecker(timeout_seconds=watch.health_timeout_seconds)
    policy = RestartPolicy(
        min_delay_seconds=watch.restart_min_seconds,
        max_delay_seconds=watch.restart_max_seconds,
        max_failures=watch.max_failures,
        failure_window_seconds=watch.failure_window_seconds,
    )

    # 1) 프로세스 감시: 백엔드, 웹 서버, 호스트 에이전트를 띄우고 지켜봅니다.
    #    프라이데이가 띄운 창만 화면을 쓰도록 뜰 때마다 화면 토큰을 새로 만듭니다(NF-08).
    screen_tokens = new_screen_tokens() if watch.screen_tokens_enabled else None
    # 구성 요소가 거듭 멈추면 알림 창으로 알립니다. 백엔드나 호스트 에이전트가 멈춘 때에도 알릴 수 있게
    # 작업 실행기가 창을 직접 띄웁니다(PW-07).
    notifier = UserFailureNotifier(
        dialog=build_trouble_dialog() if watch.failure_dialog_enabled else None,
        locale=settings.app.locale,
        retry_seconds=watch.failure_window_seconds,
        repeat_seconds=watch.failure_dialog_repeat_seconds,
    )
    supervisor = ProcessSupervisor(
        registry=build_default_registry(settings, screen_tokens),
        launcher=launcher,
        health_checker=health_checker,
        notifier=notifier,
        policy=policy,
        timings=SupervisorTimings(
            poll_seconds=watch.poll_seconds,
            startup_grace_seconds=watch.startup_grace_seconds,
            unhealthy_threshold=watch.unhealthy_threshold,
            stop_timeout_seconds=watch.stop_timeout_seconds,
        ),
    )

    # 2) GPU 관리자: 자리 배정을 읽어 추론 서버를 올리고 내립니다(IF-04, IF-06).
    database_engine = create_engine(settings.database)
    session_factory = create_session_factory(database_engine)
    storage = LocalFileStorage(settings.storage.resolved_root)
    gpu_probe = NvidiaSmiProbe(settings.inference_server.nvidia_smi_path)
    gpu_manager = InferenceServerManager(
        session_factory=session_factory,
        storage=storage,
        launcher=launcher,
        health_checker=health_checker,
        probe=gpu_probe,
        server=settings.inference_server,
        link=settings.engine_link,
        gpu=settings.gpu,
        # 음성 서버가 GPU에서 쓰는 몫은 자리의 예산에서 미리 떼어 둡니다.
        speech_reserved_mb=speech_gpu_reserve_mb(
            settings.gpu, settings.speech_servers, settings.stt, settings.tts
        ),
        policy=policy,
        stop_timeout_seconds=watch.stop_timeout_seconds,
        notifier=notifier,
    )

    # 음성 인식 서버(EU-06)와 음성 합성 서버(EU-07)를 운영 모드에 맞게 올리고 내립니다(IF-07).
    speech_servers = SpeechServerManager(
        servers=build_speech_servers(
            settings.speech_servers, settings.speech_link, settings.stt, settings.tts
        ),
        launcher=launcher,
        health_checker=health_checker,
        mode_reader=build_mode_reader(session_factory),
        policy=policy,
        settings=settings.speech_servers,
        stop_timeout_seconds=watch.stop_timeout_seconds,
        notifier=notifier,
    )

    # GPU 메모리를 간격마다 재서 백엔드가 읽을 자리에 적습니다(시스템 판, PC 상태 조회).
    gpu_monitor = GpuMemoryMonitor(
        probe=gpu_probe,
        session_factory=session_factory,
        interval_seconds=settings.gpu.monitor_seconds,
    )

    # 양보할 프로그램이 켜져 있는 동안 운영 모드를 바꿉니다. 바뀌면 서버를 바로 맞춥니다(NF-03).
    yield_watcher = YieldWatcher(
        probe=PsutilProgramProbe(),
        session_factory=session_factory,
        interval_seconds=settings.gpu.yield_watch_seconds,
        return_seconds=settings.gpu.yield_return_seconds,
        listeners=(speech_servers.reconcile, gpu_manager.reconcile),
    )

    # 3) 작업 큐: 등록된 긴 작업을 집어 처리합니다. 모델 가져오기, 학습 데이터 묶음 만들기, 모델 평가, 자동 점수, 백업입니다.
    model_import = ModelImportHandler(
        session_factory=session_factory,
        storage=storage,
        downloader=HttpModelDownloader(
            storage,
            timeout_seconds=settings.jobs.download_timeout_seconds,
            retries=settings.jobs.download_retries,
        ),
        launcher=gpu_manager,
        chat_trial=EngineChatTrial(settings.engine_link),
    )
    dataset_export = DatasetExportHandler(session_factory=session_factory, storage=storage)
    model_eval = ModelEvalHandler(
        session_factory=session_factory,
        launcher=gpu_manager,
        engine_factory=trial_engine_factory(settings.engine_link),
    )
    auto_score = AutoScoreHandler(
        session_factory=session_factory,
        servers=gpu_manager,
        engine_factory=trial_engine_factory(settings.engine_link),
        judge_base_url=settings.engine_link.base_url(JUDGE_SLOT),
        settings=settings.auto_score,
        collection_default=settings.feedback.collection_default,
    )
    backup = BackupHandler(
        session_factory=session_factory,
        storage=storage,
        dumper=PostgresDumper(
            database=settings.database,
            pg_dump_path=settings.backup.pg_dump_path,
            pg_restore_path=settings.backup.pg_restore_path,
            timeout_seconds=settings.backup.timeout_seconds,
        ),
        keep=settings.backup.keep,
        timezone=settings.app.timezone,
    )
    job_runner = JobRunner(
        session_factory=session_factory,
        handlers=[model_import, dataset_export, model_eval, auto_score, backup],
        settings=settings.jobs,
    )

    # 쉬는 시간마다, 평가가 없는 답에 점수를 매기는 작업을 큐에 넣습니다(TR-10).
    auto_score_planner = AutoScorePlanner(
        session_factory=session_factory,
        servers=gpu_manager,
        settings=settings.auto_score,
        collection_default=settings.feedback.collection_default,
    )

    # 자동 백업을 할 때가 되면 백업 작업을 큐에 넣습니다(NF-19).
    backup_planner = BackupPlanner(
        session_factory=session_factory,
        storage=storage,
        settings=settings.backup,
        timezone=settings.app.timezone,
    )

    # 4) 예약 시계: 시각이 된 알람과 예약의 수행 기록을 만들고 다음 시각을 적습니다(SC-06, SC-07).
    schedule_clock = ScheduleClock(
        session_factory=session_factory,
        timezone=settings.app.timezone,
        settings=settings.schedules,
    )

    # 5) 알람 울리기: 울려야 하는 알람의 목록을 호스트 에이전트에 알립니다(IF-08, SC-02).
    agent_link = AgentLinkServer(settings.agent_link)
    alarm_ringer = AlarmRinger(
        session_factory=session_factory,
        bell=agent_link,
        settings=settings.alarm,
        tick_seconds=settings.schedules.tick_seconds,
    )

    # 6) PC 깨우기: 예약보다 조금 먼저 PC를 깨우고, 울리거나 수행하는 동안 깨워 둡니다(SC-05, PW-02).
    wake_keeper = WakeKeeper(
        session_factory=session_factory,
        timer=build_wake_timer(),
        lock=build_awake_lock(),
        settings=settings.wake,
    )

    return SchedulerParts(
        supervisor=supervisor,
        gpu_manager=gpu_manager,
        speech_servers=speech_servers,
        gpu_monitor=gpu_monitor,
        yield_watcher=yield_watcher,
        job_runner=job_runner,
        auto_score_planner=auto_score_planner,
        backup_planner=backup_planner,
        schedule_clock=schedule_clock,
        alarm_ringer=alarm_ringer,
        wake_keeper=wake_keeper,
        agent_link=agent_link,
        health_checker=health_checker,
        database_engine=database_engine,
    )
