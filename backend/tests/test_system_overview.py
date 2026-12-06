"""
@file test_system_overview.py
@description 시스템 판이 읽는 운영 모드, GPU 메모리, 대화 모델을 실제 DB에서 확인합니다.
@module backend.tests.test_system_overview
"""

import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy.ext.asyncio import AsyncEngine

from backend.app.core.app import create_app
from backend.app.schemas.system import GpuMemoryView
from backend.app.services.system_overview_service import MAIN_MODEL_SLOT, SystemOverviewService
from backend.tests.conftest import WEB_TOKEN, build_test_settings
from shared.config.settings import GpuSettings
from shared.db.engine import SessionFactory, create_session_factory, session_scope
from shared.db.repositories.models_repository import ModelsRepository
from shared.db.repositories.settings_repository import SettingsRepository
from shared.db.tables.models import ModelRow
from shared.domain.gpu_status import GPU_MEMORY_SETTING_KEY, GpuMemoryStatus
from shared.domain.models import ModelFormat, ModelKind, ModelStatus, OriginKind
from shared.domain.operating_mode import OPERATING_MODE_SETTING_KEY, OperatingMode
from shared.domain.yield_policy import YIELDING_TO_SETTING_KEY
from shared.protocol.service_token import build_authorization_value

_NOON = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)
# 다른 테스트가 쓰는 일반 모드의 자리를 건드리지 않게, 양보 모드에서 확인합니다.
_MODE = OperatingMode.YIELD
_GPU = GpuSettings(monitor_seconds=5, _env_file=None)


@pytest.fixture
async def session_factory(db_engine: AsyncEngine) -> AsyncIterator[SessionFactory]:
    """운영 모드를 양보로 두고, 끝나면 이 테스트가 적은 것을 지웁니다."""
    factory = create_session_factory(db_engine)

    async def reset(mode: str | None) -> None:
        async with session_scope(factory) as session:
            settings = SettingsRepository(session)
            await settings.delete(GPU_MEMORY_SETTING_KEY)
            await settings.delete(OPERATING_MODE_SETTING_KEY)
            await settings.delete(YIELDING_TO_SETTING_KEY)
            if mode is not None:
                await settings.set(OPERATING_MODE_SETTING_KEY, mode)
            await ModelsRepository(session).assign_slot(_MODE, MAIN_MODEL_SLOT, None, budget={})

    await reset(_MODE.value)
    yield factory
    await reset(None)


def _service(factory: SessionFactory, *, now: datetime = _NOON) -> SystemOverviewService:
    return SystemOverviewService(session_factory=factory, gpu=_GPU, now=lambda: now)


async def _write_gpu(factory: SessionFactory, status: GpuMemoryStatus) -> None:
    async with session_scope(factory) as session:
        await SettingsRepository(session).set(GPU_MEMORY_SETTING_KEY, status.to_setting())


async def _plug_model(factory: SessionFactory, name: str) -> None:
    """모델 하나를 등록해 양보 모드의 대화 자리에 꽂습니다."""
    async with session_scope(factory) as session:
        models = ModelsRepository(session)
        model = await models.add(
            ModelRow(
                name=name,
                version="1",
                kind=ModelKind.CHAT.value,
                model_format=ModelFormat.GGUF.value,
                origin_kind=OriginKind.LOCAL_FILE.value,
                origin_ref="model.gguf",
                size_bytes=1024,
                measurements={},
                status=ModelStatus.AVAILABLE.value,
            )
        )
        await models.assign_slot(_MODE, MAIN_MODEL_SLOT, model.id, budget={})


async def test_overview_reads_mode_gpu_memory_and_main_model(
    session_factory: SessionFactory,
) -> None:
    name = f"Gemma 4 31B {uuid.uuid4().hex[:8]}"
    await _plug_model(session_factory, name)
    measured = GpuMemoryStatus(measured_at=_NOON, used_mb=22630, total_mb=32768)
    await _write_gpu(session_factory, measured)

    overview = await _service(session_factory, now=_NOON + timedelta(seconds=4)).read()

    assert overview.operating_mode is OperatingMode.YIELD
    assert overview.gpu_memory == GpuMemoryView(used_mb=22630, total_mb=32768)
    assert overview.main_model == name


async def test_overview_names_the_program_it_is_yielding_to(
    session_factory: SessionFactory,
) -> None:
    async with session_scope(session_factory) as session:
        await SettingsRepository(session).set(YIELDING_TO_SETTING_KEY, "game.exe")

    assert (await _service(session_factory).read()).yielding_to == "game.exe"

    # 일반 모드로 돌아왔으면 남아 있는 이름은 보이지 않습니다.
    async with session_scope(session_factory) as session:
        await SettingsRepository(session).set(OPERATING_MODE_SETTING_KEY, "normal")

    assert (await _service(session_factory).read()).yielding_to is None


async def test_overview_admits_what_it_does_not_know(session_factory: SessionFactory) -> None:
    # 작업 실행기가 아직 한 번도 재지 않았고, 대화 자리도 비어 있습니다.
    overview = await _service(session_factory).read()

    assert overview.gpu_memory is None
    assert overview.main_model is None


async def test_stale_measurement_is_not_shown_as_current(session_factory: SessionFactory) -> None:
    measured = GpuMemoryStatus(measured_at=_NOON, used_mb=22630, total_mb=32768)
    await _write_gpu(session_factory, measured)
    fresh = _service(session_factory, now=_NOON + timedelta(seconds=15))
    stale = _service(session_factory, now=_NOON + timedelta(seconds=16))

    # 간격(5초)의 세 배까지는 믿고, 그보다 오래됐으면 작업 실행기가 멈춘 것으로 봅니다.
    assert await fresh.read_gpu_memory() == GpuMemoryView(used_mb=22630, total_mb=32768)
    assert await stale.read_gpu_memory() is None
    assert (await stale.read()).gpu_memory is None


async def test_unmeasurable_gpu_is_unknown(session_factory: SessionFactory) -> None:
    # GPU나 재는 도구가 없으면 작업 실행기가 값 없이 적습니다.
    await _write_gpu(
        session_factory, GpuMemoryStatus(measured_at=_NOON, used_mb=None, total_mb=None)
    )

    assert await _service(session_factory).read_gpu_memory() is None


async def test_broken_setting_is_unknown(session_factory: SessionFactory) -> None:
    async with session_scope(session_factory) as session:
        await SettingsRepository(session).set(GPU_MEMORY_SETTING_KEY, "22630 / 32768")

    assert await _service(session_factory).read_gpu_memory() is None


def _app(db_engine: AsyncEngine) -> FastAPI:
    return create_app(build_test_settings(gpu=_GPU), engine=db_engine)


async def test_overview_api_answers_the_web_server_only(
    db_engine: AsyncEngine, session_factory: SessionFactory
) -> None:
    now = datetime.now(UTC)
    await _write_gpu(session_factory, GpuMemoryStatus(measured_at=now, used_mb=1024, total_mb=8192))
    transport = httpx.ASGITransport(app=_app(db_engine))
    headers = {"Authorization": build_authorization_value(WEB_TOKEN)}

    async with httpx.AsyncClient(transport=transport, base_url="http://backend.test") as client:
        refused = await client.get("/system/overview")
        answered = await client.get("/system/overview", headers=headers)

    # 서비스 토큰이 없으면 답하지 않습니다(규칙 8).
    assert refused.status_code == 401
    assert answered.status_code == 200
    assert answered.json() == {
        "operating_mode": "yield",
        "yielding_to": None,
        "gpu_memory": {"used_mb": 1024, "total_mb": 8192},
        "main_model": None,
    }
