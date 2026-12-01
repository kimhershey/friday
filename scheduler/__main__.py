"""
@file __main__.py
@description 작업 실행기 본체(EU-04)의 실행 진입점입니다. 저장소 루트에서 `python -m scheduler`로 띄웁니다.
@module scheduler.__main__

지금은 프로세스 감시만 돌립니다. 예약 발동, 작업 큐, GPU 관리자, 전원은 해당 구현 단계에서 더합니다.
"""

import asyncio
import logging
import signal
from types import FrameType

from scheduler.settings import SchedulerSettings, load_scheduler_settings
from scheduler.watch.adapters import (
    AsyncioProcessLauncher,
    HttpHealthChecker,
    LoggingFailureNotifier,
)
from scheduler.watch.restart_policy import RestartPolicy
from scheduler.watch.supervisor import ProcessSupervisor, SupervisorTimings
from scheduler.watch.units import build_default_registry
from shared.logging.setup import configure_logging

logger = logging.getLogger(__name__)


def _install_stop_signals(stop_event: asyncio.Event) -> None:
    """
    끝내라는 신호를 받으면 감시를 멈추게 합니다.

    Windows에서는 이벤트 루프의 신호 처리기를 쓸 수 없어 signal 모듈로 겁니다.
    """
    loop = asyncio.get_running_loop()

    def _request_stop(_signal_number: int, _frame: FrameType | None) -> None:
        loop.call_soon_threadsafe(stop_event.set)

    signal.signal(signal.SIGINT, _request_stop)
    signal.signal(signal.SIGTERM, _request_stop)
    # Windows의 Ctrl+Break.
    sigbreak = getattr(signal, "SIGBREAK", None)
    if sigbreak is not None:
        signal.signal(sigbreak, _request_stop)


async def run(settings: SchedulerSettings) -> None:
    """
    작업 실행기 본체를 돌립니다.

    @param settings: 검증된 작업 실행기 설정
    """
    watch = settings.watch
    health_checker = HttpHealthChecker(timeout_seconds=watch.health_timeout_seconds)
    supervisor = ProcessSupervisor(
        registry=build_default_registry(settings),
        launcher=AsyncioProcessLauncher(),
        health_checker=health_checker,
        notifier=LoggingFailureNotifier(),
        policy=RestartPolicy(
            min_delay_seconds=watch.restart_min_seconds,
            max_delay_seconds=watch.restart_max_seconds,
            max_failures=watch.max_failures,
            failure_window_seconds=watch.failure_window_seconds,
        ),
        timings=SupervisorTimings(
            poll_seconds=watch.poll_seconds,
            startup_grace_seconds=watch.startup_grace_seconds,
            unhealthy_threshold=watch.unhealthy_threshold,
            stop_timeout_seconds=watch.stop_timeout_seconds,
        ),
    )

    stop_event = asyncio.Event()
    _install_stop_signals(stop_event)
    logger.info("작업 실행기 시작")
    try:
        await supervisor.run(stop_event)
    finally:
        await health_checker.aclose()
        logger.info("작업 실행기 종료")


def main() -> None:
    """설정을 읽고 작업 실행기 본체를 띄웁니다."""
    settings = load_scheduler_settings()
    configure_logging("scheduler", settings.logging)
    asyncio.run(run(settings))


if __name__ == "__main__":
    main()
