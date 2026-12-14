"""
@file startup.py
@description 작업 실행기 — 뜰 때 내장 DB를 띄우고 DB의 변경 이력을 최신으로 올립니다. 새 버전을 받은 뒤에 따로 명령을 돌리지 않아도 됩니다.
@module scheduler.startup

설치 파일로 설치한 프라이데이는 PostgreSQL을 함께 놓습니다. 그때는 작업 실행기가 뜰 때 띄우고 끝날 때 내립니다.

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
from shared.system.postgres_server import PostgresServer, PostgresServerError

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


async def start_database_server(server: PostgresServer | None) -> bool:
    """
    내장 DB를 띄웁니다. 띄우지 못해도 작업 실행기는 이어서 뜨고, 시스템 판의 데이터베이스 줄에 문제가 보입니다.

    @param server: 내장 DB의 어댑터. 프라이데이가 DB를 직접 띄우지 않는 설치면 None
    @returns: 떠 있으면 True. 내장 DB를 쓰지 않거나 띄우지 못했으면 False
    """
    if server is None:
        return False
    if not server.is_initialized:
        logger.error(
            "내장 DB의 자료 폴더가 아직 없습니다. 프라이데이의 실행 파일로 시작하면 처음에 만듭니다"
        )
        return False
    try:
        await server.start()
    except PostgresServerError as error:
        logger.error("%s", error)
        return False
    logger.info("내장 DB를 띄웠습니다")
    return True


async def stop_database_server(server: PostgresServer | None) -> None:
    """
    내장 DB를 내립니다. 내리지 못해도 오류를 올리지 않고 로그에 남깁니다.

    @param server: 내장 DB의 어댑터. 프라이데이가 DB를 직접 띄우지 않는 설치면 None
    """
    if server is None or not server.is_initialized:
        return
    try:
        await server.stop()
    except PostgresServerError as error:
        logger.error("%s", error)
        return
    logger.info("내장 DB를 내렸습니다")
