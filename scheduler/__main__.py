"""
@file __main__.py
@description 작업 실행기 본체(EU-04)의 실행 진입점입니다. 저장소 루트에서 `python -m scheduler`로 띄웁니다.
@module scheduler.__main__

뜰 때 DB의 변경 이력을 최신으로 올린 뒤, 프로세스 감시, GPU 관리자, 작업 큐, 예약 시계 등을 함께 돌립니다.
"""

import asyncio
import logging
import signal
from types import FrameType

from scheduler.assembly import build_scheduler_parts
from scheduler.settings import SchedulerSettings, load_scheduler_settings
from scheduler.startup import prepare_database
from shared.db.migrate import upgrade_all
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
    parts = build_scheduler_parts(settings)
    stop_event = asyncio.Event()
    _install_stop_signals(stop_event)
    logger.info("작업 실행기 시작")
    database_url = settings.database.url
    try:
        # 백엔드를 띄우기 전에 DB의 변경 이력을 최신으로 올립니다.
        await prepare_database(lambda: upgrade_all(database_url), settings.startup, stop_event)
        await parts.run(stop_event)
    finally:
        await parts.aclose()
        logger.info("작업 실행기 종료")


def main() -> None:
    """설정을 읽고 작업 실행기 본체를 띄웁니다."""
    settings = load_scheduler_settings()
    configure_logging("scheduler", settings.logging)
    asyncio.run(run(settings))


if __name__ == "__main__":
    main()
