"""
@file test_startup.py
@description 작업 실행기가 뜰 때 DB의 변경 이력을 올리는 준비가, DB가 늦게 뜨거나 이력이 맞지 않을 때 어떻게 하는지 확인합니다.
@module scheduler.tests.test_startup
"""

import asyncio

from alembic.util.exc import CommandError

from scheduler.startup import prepare_database
from shared.config.settings import StartupSettings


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
