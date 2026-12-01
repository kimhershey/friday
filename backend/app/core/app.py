"""
@file app.py
@description 기반(SVC-CORE-01) — 백엔드 앱을 조립합니다. 설정, 저장소, 서비스, router를 잇습니다.
@module backend.app.core.app
"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from sqlalchemy.ext.asyncio import AsyncEngine

from backend.app.adapters.database_trace_sink import DatabaseTraceSink
from backend.app.adapters.llama_cpp_engines import LlamaCppEngineProvider
from backend.app.core.errors import install_error_handlers
from backend.app.core.settings import BackendSettings
from backend.app.ports.chat_engines import ChatEngineProvider
from backend.app.repositories.health_repository import HealthRepository
from backend.app.routers import conversations, health, host_link
from backend.app.services.conversation_service import ConversationService
from backend.app.services.health_service import HealthService
from backend.app.services.host_connection_service import HostConnectionService
from backend.app.services.slot_runtime_service import SlotRuntimeService
from shared.config.settings import Environment
from shared.db.engine import create_engine, create_session_factory


def create_app(
    settings: BackendSettings,
    *,
    engine: AsyncEngine | None = None,
    chat_engines: ChatEngineProvider | None = None,
) -> FastAPI:
    """
    백엔드 앱을 만듭니다.

    @param settings: 검증된 백엔드 설정
    @param engine: 이미 만든 DB 엔진. 테스트에서 넣고, 비우면 설정으로 만듭니다.
    @param chat_engines: 자리별 추론 엔진을 내주는 어댑터. 테스트에서 넣고, 비우면 llama.cpp 서버를 씁니다.
    @returns: FastAPI 앱
    """
    owns_engine = engine is None
    database_engine = engine if engine is not None else create_engine(settings.database)
    engine_provider = (
        chat_engines if chat_engines is not None else LlamaCppEngineProvider(settings.engine_link)
    )

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        yield
        await engine_provider.aclose()
        # 앱이 만든 엔진만 앱이 닫습니다.
        if owns_engine:
            await database_engine.dispose()

    # API 문서는 개발 환경에서만 엽니다.
    is_development = settings.app.env is Environment.DEVELOPMENT
    app = FastAPI(
        title="FRIDAY Backend",
        version="0.1.0",
        lifespan=lifespan,
        docs_url="/docs" if is_development else None,
        redoc_url=None,
        openapi_url="/openapi.json" if is_development else None,
    )

    # 저장소와 서비스를 만들어 앱에 싣습니다. router는 여기서 꺼내 씁니다.
    host_connection_service = HostConnectionService(
        heartbeat_seconds=settings.agent_link.heartbeat_seconds,
    )
    health_service = HealthService(
        health_repository=HealthRepository(database_engine),
        host_connection_service=host_connection_service,
    )
    session_factory = create_session_factory(database_engine)
    slot_runtime_service = SlotRuntimeService(
        session_factory=session_factory,
        engines=engine_provider,
        trace_sink=DatabaseTraceSink(session_factory),
    )
    conversation_service = ConversationService(
        session_factory=session_factory,
        slot_runtime=slot_runtime_service,
        timezone=settings.app.timezone,
    )

    app.state.settings = settings
    app.state.engine = database_engine
    app.state.session_factory = session_factory
    app.state.slot_runtime_service = slot_runtime_service
    app.state.conversation_service = conversation_service
    app.state.host_connection_service = host_connection_service
    app.state.health_service = health_service

    install_error_handlers(app)
    app.include_router(health.router)
    app.include_router(host_link.router)
    app.include_router(conversations.router)
    return app
