"""
@file startup.py
@description 작업 실행기 — 뜰 때 DB의 변경 이력을 최신으로 올립니다. 새 버전을 받은 뒤에 따로 명령을 돌리지 않아도 됩니다.
@module scheduler.startup

작업 실행기가 가장 먼저 뜨고 백엔드를 띄우므로, 백엔드가 뜨기 전에 여기서 올립니다.
DB가 아직 뜨지 않았으면 정해 둔 시간까지 다시 해 보고, 그래도 안 되면 올리지 못한 채로 시작합니다.
그때는 시스템 판의 데이터베이스 줄에 문제가 보입니다.
"""

import asyncio
import contextlib
import logging
from collections.abc import Callable

from alembic.util.exc import CommandError

from shared.config.settings import StartupSettings

logger = logging.getLogger(__name__)


async def prepare_database(
    migrate: Callable[[], None],
    settings: StartupSettings,
    stop_event: asyncio.Event,
) -> bool:
    """
    DB의 변경 이력을 최신으로 올립니다.

    @param migrate: 변경 이력을 올리는 함수. 다른 스레드에서 부릅니다.
    @param settings: 올릴지와, DB를 기다리는 시간
    @param stop_event: 켜지면 기다리지 않고 돌아옵니다.
    @returns: 올렸으면 True. 꺼 두었거나 올리지 못했으면 False
    """
    if not settings.migrate:
        logger.info("DB의 변경 이력을 올리지 않습니다(FRIDAY_STARTUP_MIGRATE=false)")
        return False

    loop = asyncio.get_running_loop()
    deadline = loop.time() + settings.database_wait_seconds
    while not stop_event.is_set():
        # 1) 올려 봅니다.
        try:
            await asyncio.to_thread(migrate)
        except CommandError:
            # 이력이 맞지 않는 것은 기다려도 풀리지 않습니다(예: 더 새로운 버전이 쓰던 DB).
            logger.exception("DB의 변경 이력을 올리지 못했습니다. 이력이 이 버전과 맞지 않습니다")
            return False
        except Exception as error:
            # 접속 정보가 섞일 수 있어 오류의 종류만 남깁니다.
            logger.warning("DB에 아직 닿지 못했습니다(%s)", type(error).__name__)
        else:
            logger.info("DB의 변경 이력을 최신으로 올렸습니다")
            return True

        # 2) 기다릴 시간이 남았으면 조금 뒤에 다시 해 봅니다.
        if loop.time() >= deadline:
            break
        with contextlib.suppress(TimeoutError):
            async with asyncio.timeout(settings.database_retry_seconds):
                await stop_event.wait()

    logger.error("DB의 변경 이력을 올리지 못한 채로 시작합니다")
    return False
