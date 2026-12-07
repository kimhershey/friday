"""
@file test_yield_watch.py
@description 양보할 프로그램이 켜져 있는 동안 운영 모드가 바뀌고, 끝나면 돌아오는지 확인합니다(NF-03).
@module scheduler.tests.test_yield_watch
"""

import asyncio
from collections.abc import AsyncIterator
from typing import Any

import psutil
import pytest
from sqlalchemy.ext.asyncio import AsyncEngine

from scheduler.gpu import program_probe
from scheduler.gpu.mode import read_operating_mode
from scheduler.gpu.program_probe import PsutilProgramProbe
from scheduler.gpu.yield_watch import YieldWatcher
from scheduler.tests.fakes import FakeProgramProbe, ManualClock
from shared.db.engine import SessionFactory, create_session_factory, session_scope
from shared.db.repositories.settings_repository import SettingsRepository
from shared.domain.operating_mode import OPERATING_MODE_SETTING_KEY, OperatingMode
from shared.domain.yield_policy import (
    YIELD_POLICY_SETTING_KEY,
    YIELDING_TO_SETTING_KEY,
    YieldMethod,
    YieldPolicy,
)

_RETURN_SECONDS = 20.0


_KEYS = (YIELD_POLICY_SETTING_KEY, OPERATING_MODE_SETTING_KEY, YIELDING_TO_SETTING_KEY)


async def _forget(db_engine: AsyncEngine) -> None:
    async with session_scope(create_session_factory(db_engine)) as session:
        for key in _KEYS:
            await SettingsRepository(session).delete(key)


@pytest.fixture(autouse=True)
async def _clean_settings(db_engine: AsyncEngine) -> AsyncIterator[None]:
    """테스트가 한 DB를 함께 쓰므로, 앞뒤로 운영 모드와 양보하는 규칙을 지웁니다."""
    await _forget(db_engine)
    yield
    await _forget(db_engine)


async def _save_policy(session_factory: SessionFactory, policy: YieldPolicy) -> None:
    async with session_scope(session_factory) as session:
        await SettingsRepository(session).set(YIELD_POLICY_SETTING_KEY, policy.to_setting())


async def _save_mode(session_factory: SessionFactory, mode: OperatingMode) -> None:
    async with session_scope(session_factory) as session:
        await SettingsRepository(session).set(OPERATING_MODE_SETTING_KEY, mode.value)


async def _yielding_to(session_factory: SessionFactory) -> Any:
    async with session_scope(session_factory) as session:
        return await SettingsRepository(session).get(YIELDING_TO_SETTING_KEY)


class _Rig:
    """감시기와 그 둘레의 가짜들."""

    def __init__(self, session_factory: SessionFactory, *, interval_seconds: float = 3.0) -> None:
        self.session_factory = session_factory
        self.probe = FakeProgramProbe()
        self.clock = ManualClock()
        self.changes = 0
        self.watcher = YieldWatcher(
            probe=self.probe,
            session_factory=session_factory,
            interval_seconds=interval_seconds,
            return_seconds=_RETURN_SECONDS,
            listeners=(self._on_change,),
            clock=self.clock,
        )

    async def _on_change(self) -> None:
        self.changes += 1

    async def mode(self) -> OperatingMode:
        return await read_operating_mode(self.session_factory)


async def test_listed_program_running_switches_to_yield_at_once(db_engine: AsyncEngine) -> None:
    rig = _Rig(create_session_factory(db_engine))
    await _save_policy(rig.session_factory, YieldPolicy(programs=("game.exe",)))
    rig.probe.names = {"explorer.exe", "Game.exe"}

    mode = await rig.watcher.check_once()

    assert mode is OperatingMode.YIELD
    assert await rig.mode() is OperatingMode.YIELD
    assert await _yielding_to(rig.session_factory) == "game.exe"
    # 서버를 맞추는 쪽에 바로 알립니다.
    assert rig.changes == 1


async def test_unload_method_switches_to_minimal(db_engine: AsyncEngine) -> None:
    rig = _Rig(create_session_factory(db_engine))
    await _save_policy(
        rig.session_factory, YieldPolicy(method=YieldMethod.UNLOAD, programs=("game.exe",))
    )
    rig.probe.names = {"game.exe"}

    assert await rig.watcher.check_once() is OperatingMode.MINIMAL
    assert await rig.mode() is OperatingMode.MINIMAL


async def test_no_listed_program_keeps_normal_and_writes_nothing(db_engine: AsyncEngine) -> None:
    rig = _Rig(create_session_factory(db_engine))
    await _save_policy(rig.session_factory, YieldPolicy(programs=("game.exe",)))
    rig.probe.names = {"explorer.exe"}

    assert await rig.watcher.check_once() is OperatingMode.NORMAL
    assert rig.changes == 0
    assert await _yielding_to(rig.session_factory) is None


async def test_normal_returns_only_after_the_program_has_been_gone_a_while(
    db_engine: AsyncEngine,
) -> None:
    rig = _Rig(create_session_factory(db_engine))
    await _save_policy(rig.session_factory, YieldPolicy(programs=("game.exe",)))
    rig.probe.names = {"game.exe"}
    await rig.watcher.check_once()

    # 프로그램이 끝난 직후에는 양보한 채로 둡니다.
    rig.probe.names = set()
    assert await rig.watcher.check_once() is OperatingMode.YIELD
    rig.clock.advance(_RETURN_SECONDS - 1)
    assert await rig.watcher.check_once() is OperatingMode.YIELD
    assert await _yielding_to(rig.session_factory) == "game.exe"

    # 정해진 시간이 지나면 돌아옵니다.
    rig.clock.advance(1)
    assert await rig.watcher.check_once() is OperatingMode.NORMAL
    assert await rig.mode() is OperatingMode.NORMAL
    assert await _yielding_to(rig.session_factory) is None
    assert rig.changes == 2


async def test_program_coming_back_restarts_the_wait(db_engine: AsyncEngine) -> None:
    rig = _Rig(create_session_factory(db_engine))
    await _save_policy(rig.session_factory, YieldPolicy(programs=("game.exe",)))
    rig.probe.names = {"game.exe"}
    await rig.watcher.check_once()

    # 꺼졌다가 기다리는 사이에 다시 켜집니다.
    rig.probe.names = set()
    await rig.watcher.check_once()
    rig.clock.advance(_RETURN_SECONDS - 1)
    rig.probe.names = {"game.exe"}
    await rig.watcher.check_once()

    # 다시 꺼지면 처음부터 기다립니다.
    rig.probe.names = set()
    rig.clock.advance(5)
    assert await rig.watcher.check_once() is OperatingMode.YIELD
    rig.clock.advance(_RETURN_SECONDS - 1)
    assert await rig.watcher.check_once() is OperatingMode.YIELD
    rig.clock.advance(1)
    assert await rig.watcher.check_once() is OperatingMode.NORMAL


async def test_yield_left_over_from_the_last_run_is_cleared_at_start(
    db_engine: AsyncEngine,
) -> None:
    rig = _Rig(create_session_factory(db_engine))
    # 양보한 채로 PC가 꺼졌다가 다시 켜진 상황입니다.
    await _save_mode(rig.session_factory, OperatingMode.YIELD)

    assert await rig.watcher.check_once() is OperatingMode.NORMAL
    assert await rig.mode() is OperatingMode.NORMAL


async def test_changing_the_method_while_yielding_switches_the_mode(
    db_engine: AsyncEngine,
) -> None:
    rig = _Rig(create_session_factory(db_engine))
    await _save_policy(rig.session_factory, YieldPolicy(programs=("game.exe",)))
    rig.probe.names = {"game.exe"}
    await rig.watcher.check_once()

    await _save_policy(
        rig.session_factory, YieldPolicy(method=YieldMethod.UNLOAD, programs=("game.exe",))
    )

    assert await rig.watcher.check_once() is OperatingMode.MINIMAL
    assert rig.changes == 2


async def test_removing_the_program_from_the_list_returns_to_normal(
    db_engine: AsyncEngine,
) -> None:
    rig = _Rig(create_session_factory(db_engine))
    await _save_policy(rig.session_factory, YieldPolicy(programs=("game.exe",)))
    rig.probe.names = {"game.exe"}
    await rig.watcher.check_once()

    # 프로그램은 켜져 있지만 목록에서 뺐습니다.
    await _save_policy(rig.session_factory, YieldPolicy())
    await rig.watcher.check_once()
    rig.clock.advance(_RETURN_SECONDS)

    assert await rig.watcher.check_once() is OperatingMode.NORMAL


async def test_mode_is_left_alone_when_programs_cannot_be_read(db_engine: AsyncEngine) -> None:
    rig = _Rig(create_session_factory(db_engine))
    await _save_policy(rig.session_factory, YieldPolicy(programs=("game.exe",)))
    rig.probe.names = {"game.exe"}
    await rig.watcher.check_once()

    rig.probe.names = None
    rig.clock.advance(_RETURN_SECONDS * 2)

    assert await rig.watcher.check_once() is None
    assert await rig.mode() is OperatingMode.YIELD


async def test_a_failing_listener_does_not_stop_the_others(db_engine: AsyncEngine) -> None:
    session_factory = create_session_factory(db_engine)
    await _save_policy(session_factory, YieldPolicy(programs=("game.exe",)))
    calls: list[str] = []

    async def broken() -> None:
        raise RuntimeError("서버를 맞추지 못함")

    async def working() -> None:
        calls.append("working")

    watcher = YieldWatcher(
        probe=FakeProgramProbe({"game.exe"}),
        session_factory=session_factory,
        interval_seconds=3.0,
        return_seconds=_RETURN_SECONDS,
        listeners=(broken, working),
    )

    assert await watcher.check_once() is OperatingMode.YIELD
    assert calls == ["working"]


async def test_watch_turned_off_never_touches_the_mode(db_engine: AsyncEngine) -> None:
    rig = _Rig(create_session_factory(db_engine), interval_seconds=0)
    await _save_policy(rig.session_factory, YieldPolicy(programs=("game.exe",)))
    rig.probe.names = {"game.exe"}

    # 간격이 0이면 돌자마자 끝납니다.
    await asyncio.wait_for(rig.watcher.run(asyncio.Event()), timeout=1)

    assert rig.watcher.is_enabled is False
    assert await rig.mode() is OperatingMode.NORMAL


async def test_run_keeps_watching_until_told_to_stop(db_engine: AsyncEngine) -> None:
    rig = _Rig(create_session_factory(db_engine), interval_seconds=0.01)
    await _save_policy(rig.session_factory, YieldPolicy(programs=("game.exe",)))
    stop_event = asyncio.Event()
    task = asyncio.create_task(rig.watcher.run(stop_event))

    # 도는 동안 프로그램이 켜지면 따라 바뀝니다.
    rig.probe.names = {"game.exe"}
    async with asyncio.timeout(5):
        while await rig.mode() is not OperatingMode.YIELD:
            await asyncio.sleep(0.01)
    stop_event.set()

    await asyncio.wait_for(task, timeout=5)


class _FakeProcess:
    """psutil이 내주는 프로세스의 흉내."""

    def __init__(self, pid: int, name: str | None) -> None:
        self.pid = pid
        self.info = {"pid": pid, "name": name}


async def test_probe_leaves_out_fridays_own_processes(monkeypatch: pytest.MonkeyPatch) -> None:
    processes = [
        _FakeProcess(10, "python.exe"),
        _FakeProcess(11, "llama-server.exe"),
        _FakeProcess(20, "game.exe"),
        _FakeProcess(21, "python.exe"),
        _FakeProcess(22, None),
    ]
    monkeypatch.setattr(program_probe, "_own_pids", lambda: {10, 11})
    monkeypatch.setattr(psutil, "process_iter", lambda attrs=None: iter(processes))

    names = await PsutilProgramProbe().list_names()

    # 프라이데이가 띄운 것(10, 11)은 빼고, 사용자가 따로 띄운 python.exe(21)는 셉니다.
    assert names == frozenset({"game.exe", "python.exe"})


async def test_probe_reads_this_machine_without_error() -> None:
    names = await PsutilProgramProbe().list_names()

    assert names is not None
    assert all(isinstance(name, str) and name for name in names)


async def test_probe_answers_unknown_when_processes_cannot_be_listed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def refuse(attrs: Any = None) -> Any:
        raise psutil.AccessDenied()

    monkeypatch.setattr(psutil, "process_iter", refuse)

    assert await PsutilProgramProbe().list_names() is None
