"""
@file conftest.py
@description 백엔드 테스트의 준비물 — 테스트용 설정과 앱을 만듭니다.
@module backend.tests.conftest
"""

import socket
import sys
import threading
from collections.abc import AsyncIterator, Iterator

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.ext.asyncio import AsyncEngine

from backend.app.core.app import create_app
from backend.app.core.settings import BackendSettings
from backend.app.services.setup_service import SETUP_COMPLETED_SETTING_KEY
from shared.config.settings import (
    AgentBackendLinkSettings,
    AlarmSettings,
    AppSettings,
    BackendEndpointSettings,
    BackupSettings,
    BriefingSettings,
    BrowserSettings,
    DatabaseSettings,
    DocumentSettings,
    EngineLinkSettings,
    Environment,
    FeedbackSettings,
    GpuSettings,
    LoggingSettings,
    McpSettings,
    ScheduleClockSettings,
    ScreenSettings,
    SpeechLinkSettings,
    StorageSettings,
    SttEngineSettings,
    ToolGatewaySettings,
    TtsEngineSettings,
    UploadLinkSettings,
    VoiceSettings,
    WebBackendLinkSettings,
    WebEndpointSettings,
)
from shared.db.engine import create_session_factory, session_scope
from shared.db.repositories.settings_repository import SettingsRepository
from shared.protocol.service_token import build_authorization_value

WEB_TOKEN = "w" * 43
AGENT_TOKEN = "a" * 43


def _closing_port() -> int:
    """
    접속을 받자마자 끊는 포트를 열어 그 번호를 내줍니다. DB가 내려간 상황을 Windows에서 빨리 만듭니다.

    Windows는 아무도 듣지 않는 포트에 접속하면 거절되기까지 2초쯤 걸립니다(SYN을 다시 보내 봄).
    백엔드는 뜰 때 DB에 아홉 번쯤 닿아 보므로, 앱을 만드는 테스트마다 준비에 20초쯤 걸려 백엔드 테스트
    전체가 몇 시간이 걸렸습니다. 받자마자 끊으면 DB 접속은 바로 실패합니다.
    """
    server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    server.bind(("127.0.0.1", 0))
    server.listen(128)

    def serve() -> None:
        while True:
            connection, _ = server.accept()
            connection.close()

    threading.Thread(target=serve, name="closed-db-port", daemon=True).start()
    port: int = server.getsockname()[1]
    return port


# DB가 내려간 상황을 만들 때 쓰는 포트. Linux는 아무도 듣지 않는 포트(바로 거절됨)를 씁니다.
_UNUSED_DB_PORT = _closing_port() if sys.platform == "win32" else 1


def build_test_settings(
    *,
    db_port: int = _UNUSED_DB_PORT,
    gpu: GpuSettings | None = None,
    upload_link: UploadLinkSettings | None = None,
    voice: VoiceSettings | None = None,
    tools: ToolGatewaySettings | None = None,
    mcp: McpSettings | None = None,
    schedules: ScheduleClockSettings | None = None,
    screen: ScreenSettings | None = None,
    feedback: FeedbackSettings | None = None,
) -> BackendSettings:
    """
    환경변수와 .env를 읽지 않는 테스트용 백엔드 설정을 만듭니다.

    @param db_port: DB 포트. 기본값은 접속이 거절되는 포트입니다.
    @param gpu: GPU 메모리 예산. 비우면 기본값
    @param upload_link: 올리기 표와 크기 한도. 비우면 기본값
    @param voice: 음성 대화의 한도. 비우면 기본값
    @param tools: 도구 게이트웨이와 승인의 한도. 비우면 기본값
    @param mcp: MCP 서버 연동의 한도와 위치. 비우면 기본값
    @param schedules: 명령 예약을 수행하는 시간의 한도. 비우면 기본값
    @param screen: 화면 보기와 화면 조작의 한도. 비우면 기본값
    @param feedback: 피드백 수집의 초기값. 비우면 기본값
    @returns: 테스트용 설정
    """
    return BackendSettings(
        app=AppSettings(env=Environment.TEST, _env_file=None),
        logging=LoggingSettings(_env_file=None),
        endpoint=BackendEndpointSettings(_env_file=None),
        database=DatabaseSettings(port=db_port, password="unused-in-tests", _env_file=None),
        web_link=WebBackendLinkSettings(token=WEB_TOKEN, _env_file=None),
        agent_link=AgentBackendLinkSettings(token=AGENT_TOKEN, _env_file=None),
        engine_link=EngineLinkSettings(_env_file=None),
        speech_link=SpeechLinkSettings(_env_file=None),
        voice=voice if voice is not None else VoiceSettings(_env_file=None),
        alarm=AlarmSettings(_env_file=None),
        # 테스트에서는 켤 때 브리핑하지 않습니다(날씨를 물으러 밖으로 나가지 않음).
        briefing=BriefingSettings(enabled=False, _env_file=None),
        schedules=(schedules if schedules is not None else ScheduleClockSettings(_env_file=None)),
        tools=tools if tools is not None else ToolGatewaySettings(_env_file=None),
        # 테스트에서는 인터넷에 닿는지 알아보러 밖으로 나가지 않습니다.
        browser=BrowserSettings(connectivity_check_seconds=0, _env_file=None),
        mcp=mcp if mcp is not None else McpSettings(_env_file=None),
        screen=screen if screen is not None else ScreenSettings(_env_file=None),
        documents=DocumentSettings(_env_file=None),
        feedback=(feedback if feedback is not None else FeedbackSettings(_env_file=None)),
        web_endpoint=WebEndpointSettings(_env_file=None),
        upload_link=upload_link if upload_link is not None else UploadLinkSettings(_env_file=None),
        storage=StorageSettings(_env_file=None),
        gpu=gpu if gpu is not None else GpuSettings(_env_file=None),
        backup=BackupSettings(_env_file=None),
        stt=SttEngineSettings(_env_file=None),
        tts=TtsEngineSettings(_env_file=None),
    )


@pytest.fixture
def app() -> FastAPI:
    """DB가 내려가 있는 상태의 백엔드 앱."""
    return create_app(build_test_settings())


@pytest.fixture
def client(app: FastAPI) -> Iterator[TestClient]:
    """백엔드 앱의 테스트 클라이언트."""
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture
def web_headers() -> dict[str, str]:
    """웹 서버가 붙이는 서비스 토큰 머리말(IF-02)."""
    return {"Authorization": build_authorization_value(WEB_TOKEN)}


@pytest.fixture
def agent_headers() -> dict[str, str]:
    """호스트 에이전트가 붙이는 서비스 토큰 머리말(IF-03)."""
    return {"Authorization": build_authorization_value(AGENT_TOKEN)}


@pytest.fixture
async def setup_completed(db_engine: AsyncEngine) -> AsyncIterator[None]:
    """
    첫 설정을 마친 상태에서 시작하고, 끝나면 지웁니다.

    첫 설정 전에는 호스트 에이전트가 붙자마자 호출 연습을 켜라는 명령을 받습니다. 붙은 뒤의 명령을
    차례대로 보는 테스트는 이 준비물로 그 명령을 빼고 봅니다.
    """
    factory = create_session_factory(db_engine)
    async with session_scope(factory) as session:
        await SettingsRepository(session).set(
            SETUP_COMPLETED_SETTING_KEY, "2026-12-01T00:00:00+00:00"
        )
    yield
    async with session_scope(factory) as session:
        await SettingsRepository(session).delete(SETUP_COMPLETED_SETTING_KEY)
