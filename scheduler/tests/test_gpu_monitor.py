"""
@file test_gpu_monitor.py
@description GPU 메모리 감시기가 잰 값을 백엔드가 읽을 자리에 적는지 확인합니다.
@module scheduler.tests.test_gpu_monitor
"""

import asyncio
from datetime import UTC, datetime

from sqlalchemy.ext.asyncio import AsyncEngine

from scheduler.gpu.monitor import GpuMemoryMonitor
from scheduler.gpu.ports import GpuMemory
from scheduler.tests.fakes import FakeGpuProbe
from shared.db.engine import SessionFactory, create_session_factory, session_scope
from shared.db.repositories.settings_repository import SettingsRepository
from shared.domain.gpu_status import (
    GPU_MEMORY_SETTING_KEY,
    GpuMemoryStatus,
    parse_gpu_memory_status,
)

_NOON = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)


async def _stored(session_factory: SessionFactory) -> GpuMemoryStatus | None:
    async with session_scope(session_factory) as session:
        value = await SettingsRepository(session).get(GPU_MEMORY_SETTING_KEY)
    return parse_gpu_memory_status(value)


def _monitor(
    session_factory: SessionFactory, probe: FakeGpuProbe, *, interval_seconds: float = 5.0
) -> GpuMemoryMonitor:
    return GpuMemoryMonitor(
        probe=probe,
        session_factory=session_factory,
        interval_seconds=interval_seconds,
        now=lambda: _NOON,
    )


async def test_measurement_is_written_where_the_backend_reads_it(db_engine: AsyncEngine) -> None:
    session_factory = create_session_factory(db_engine)
    probe = FakeGpuProbe([GpuMemory(used_mb=22630, total_mb=32768)])

    written = await _monitor(session_factory, probe).measure_once()

    expected = GpuMemoryStatus(measured_at=_NOON, used_mb=22630, total_mb=32768)
    assert written == expected
    assert await _stored(session_factory) == expected


async def test_later_measurement_replaces_the_earlier_one(db_engine: AsyncEngine) -> None:
    session_factory = create_session_factory(db_engine)
    probe = FakeGpuProbe(
        [GpuMemory(used_mb=1000, total_mb=32768), GpuMemory(used_mb=2000, total_mb=32768)]
    )
    monitor = _monitor(session_factory, probe)

    await monitor.measure_once()
    await monitor.measure_once()

    stored = await _stored(session_factory)
    assert stored is not None and stored.used_mb == 2000


async def test_missing_gpu_is_recorded_as_unmeasurable(db_engine: AsyncEngine) -> None:
    session_factory = create_session_factory(db_engine)

    # 재는 도구가 없으면 값이 오지 않습니다.
    await _monitor(session_factory, FakeGpuProbe([])).measure_once()

    stored = await _stored(session_factory)
    # 낡은 값이 남지 않게, 잰 시각과 함께 "잴 수 없음"을 적습니다.
    assert stored == GpuMemoryStatus(measured_at=_NOON, used_mb=None, total_mb=None)


async def test_run_keeps_measuring_until_told_to_stop(db_engine: AsyncEngine) -> None:
    session_factory = create_session_factory(db_engine)
    readings: list[GpuMemory | None] = [
        GpuMemory(used_mb=index, total_mb=100) for index in range(1, 50)
    ]
    probe = FakeGpuProbe(readings)
    monitor = _monitor(session_factory, probe, interval_seconds=0.01)
    stop_event = asyncio.Event()

    task = asyncio.create_task(monitor.run(stop_event))
    async with asyncio.timeout(5):
        while len(probe.readings) > len(readings) - 3:
            await asyncio.sleep(0.01)
    stop_event.set()
    async with asyncio.timeout(5):
        await task

    stored = await _stored(session_factory)
    assert stored is not None and stored.used_mb is not None and stored.used_mb >= 3


async def test_zero_interval_turns_the_monitor_off(db_engine: AsyncEngine) -> None:
    session_factory = create_session_factory(db_engine)
    async with session_scope(session_factory) as session:
        await SettingsRepository(session).delete(GPU_MEMORY_SETTING_KEY)
    probe = FakeGpuProbe([GpuMemory(used_mb=1, total_mb=2)])
    monitor = _monitor(session_factory, probe, interval_seconds=0)

    async with asyncio.timeout(5):
        await monitor.run(asyncio.Event())

    assert monitor.is_enabled is False
    assert len(probe.readings) == 1
    assert await _stored(session_factory) is None
