"""
@file test_startup.py
@description 작업 실행기가 뜰 때 내장 DB를 띄우고 DB의 변경 이력을 올리는 준비가, DB가 늦게 뜨거나 이력이 맞지 않을 때 어떻게 하는지 확인합니다.
@module scheduler.tests.test_startup
"""

import asyncio
from typing import cast

from alembic.util.exc import CommandError

from scheduler.startup import prepare_database, start_database_server, stop_database_server
from shared.config.settings import StartupSettings
from shared.system.postgres_server import PostgresServer, PostgresServerError


def _settings(**values: object) -> StartupSettings:
    defaults: dict[str, object] = {"database_wait_seconds": 5, "database_retry_seconds": 0.01}
    return StartupSettings(**{**defaults, **values}, _env_file=None)  # type: ignore[arg-type]


async def test_migrates_once_when_the_database_is_up() -> None:
    calls: list[int] = []

    done = await prepare_database(lambda: calls.append(1), _settings(), asyncio.Event())

    assert done is True
    assert calls == [1]


async def test_tries_again_until_the_database_comes_up() -> None:
    calls: list[int] = []

    def _migrate() -> None:
        calls.append(1)
        if len(calls) < 3:
            raise ConnectionRefusedError

    done = await prepare_database(_migrate, _settings(), asyncio.Event())

    assert done is True
    assert len(calls) == 3


async def test_starts_anyway_when_the_database_never_comes_up() -> None:
    calls: list[int] = []

    def _migrate() -> None:
        calls.append(1)
        raise ConnectionRefusedError

    done = await prepare_database(_migrate, _settings(database_wait_seconds=0.05), asyncio.Event())

    assert done is False
    assert calls


async def test_does_not_retry_when_the_history_does_not_match() -> None:
    calls: list[int] = []

    def _migrate() -> None:
        calls.append(1)
        raise CommandError("Can't locate revision identified by 'future_0009'")

    done = await prepare_database(_migrate, _settings(), asyncio.Event())

    assert done is False
    assert calls == [1]


async def test_does_nothing_when_turned_off() -> None:
    calls: list[int] = []

    done = await prepare_database(
        lambda: calls.append(1), _settings(migrate=False), asyncio.Event()
    )

    assert done is False
    assert calls == []


async def test_stops_waiting_when_asked_to_stop() -> None:
    stop_event = asyncio.Event()

    def _migrate() -> None:
        stop_event.set()
        raise ConnectionRefusedError

    done = await prepare_database(
        _migrate, _settings(database_wait_seconds=600, database_retry_seconds=60), stop_event
    )

    assert done is False


class _FakeServer:
    """띄우고 내린 것을 적어 두는 내장 DB."""

    def __init__(self, *, initialized: bool = True, fail: bool = False) -> None:
        self.is_initialized = initialized
        self.fail = fail
        self.events: list[str] = []

    async def start(self) -> None:
        if self.fail:
            raise PostgresServerError("내장 DB를 띄우지 못했습니다.")
        self.events.append("start")

    async def stop(self) -> None:
        if self.fail:
            raise PostgresServerError("내장 DB를 내리지 못했습니다.")
        self.events.append("stop")


async def test_bundled_database_is_started_and_stopped() -> None:
    server = _FakeServer()

    started = await start_database_server(cast(PostgresServer, server))
    await stop_database_server(cast(PostgresServer, server))

    assert started is True
    assert server.events == ["start", "stop"]


async def test_nothing_happens_without_a_bundled_database() -> None:
    assert await start_database_server(None) is False
    await stop_database_server(None)


async def test_scheduler_keeps_going_when_the_bundled_database_does_not_start() -> None:
    # 자료 폴더가 아직 없거나 띄우지 못해도 오류를 올리지 않습니다. 시스템 판에 문제가 보입니다.
    not_created = _FakeServer(initialized=False)
    broken = _FakeServer(fail=True)

    assert await start_database_server(cast(PostgresServer, not_created)) is False
    assert await start_database_server(cast(PostgresServer, broken)) is False
    await stop_database_server(cast(PostgresServer, not_created))
    await stop_database_server(cast(PostgresServer, broken))

    assert not_created.events == []
