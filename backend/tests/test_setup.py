"""
@file test_setup.py
@description 첫 설정 화면(UI-18)이 읽는 이 PC의 점검과 모델의 상태, 첫 설정을 마치는 API를 실제 PostgreSQL에서 확인합니다.
@module backend.tests.test_setup
"""

import uuid
from collections.abc import AsyncIterator
from pathlib import Path

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy.ext.asyncio import AsyncEngine

from backend.app.adapters.http_speech_server_probe import HttpSpeechServerProbe
from backend.app.adapters.installed_chrome_locator import InstalledChromeLocator
from backend.app.core.app import create_app
from backend.app.ports.setup_probes import SpeechServerKind
from backend.app.schemas.setup import CheckState
from backend.app.services.setup_service import SETUP_COMPLETED_SETTING_KEY, check_os
from backend.app.services.system_overview_service import MAIN_MODEL_SLOT
from backend.tests.conftest import WEB_TOKEN, build_test_settings
from shared.config.settings import BrowserSettings, SpeechLinkSettings
from shared.db.engine import SessionFactory, create_session_factory, session_scope
from shared.db.repositories.models_repository import ModelsRepository
from shared.db.repositories.settings_repository import SettingsRepository
from shared.db.tables.models import ModelRow
from shared.domain.models import ModelFormat, ModelKind, ModelStatus, OriginKind
from shared.domain.operating_mode import OperatingMode
from shared.protocol.host_link import HostHello
from shared.protocol.service_token import build_authorization_value
from shared.protocol.speech_link import SPEECH_HEALTH_PATH, SpeechEngineState
from shared.storage.local_file_storage import LocalFileStorage

_HEADERS = {"Authorization": build_authorization_value(WEB_TOKEN)}
_PATH = "/setup"
_LINK = SpeechLinkSettings(_env_file=None)


class FakeSpeechProbe:
    """음성 서버의 상태를 정해 둔 대로 답하는 가짜."""

    def __init__(self, states: dict[SpeechServerKind, SpeechEngineState | None]) -> None:
        self.states = states
        self.asked: list[SpeechServerKind] = []

    async def read_state(self, server: SpeechServerKind) -> SpeechEngineState | None:
        self.asked.append(server)
        return self.states.get(server)

    async def aclose(self) -> None:
        return None


class FakeChromeLocator:
    """Chrome이 있는지 정해 둔 대로 답하는 가짜."""

    def __init__(self, *, installed: bool) -> None:
        self._installed = installed

    async def is_installed(self) -> bool:
        return self._installed


# ── 운영체제 점검 ─────────────────────────────────────────────


def _hello(platform: str, os_version: str) -> HostHello:
    return HostHello(agent_version="0.1.0", platform=platform, os_version=os_version)


@pytest.mark.parametrize(
    ("hello", "state"),
    [
        (None, CheckState.UNKNOWN),
        (_hello("win32", "10.0.22631"), CheckState.OK),
        (_hello("win32", "10.0.22000"), CheckState.OK),
        # Windows 10은 앞의 두 자리가 같고 빌드만 작습니다.
        (_hello("win32", "10.0.19045"), CheckState.PROBLEM),
        (_hello("linux", "#1 SMP"), CheckState.PROBLEM),
        # 판 번호를 알리지 않는 옛 에이전트는 10인지 11인지 가릴 수 없습니다.
        (_hello("win32", ""), CheckState.UNKNOWN),
        (_hello("win32", "eleven"), CheckState.UNKNOWN),
    ],
)
def test_os_check_reads_the_windows_build(hello: HostHello | None, state: CheckState) -> None:
    assert check_os(hello).state is state


def test_os_check_shows_what_the_agent_reported() -> None:
    check = check_os(_hello("win32", "10.0.19045"))

    assert (check.platform, check.version) == ("win32", "10.0.19045")


# ── 어댑터 ───────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("response", "expected"),
    [
        (httpx.Response(200, json={"state": "ready"}), SpeechEngineState.READY),
        # 올리는 중이거나 실패했으면 503이지만 본문의 상태를 읽습니다.
        (httpx.Response(503, json={"state": "loading"}), SpeechEngineState.LOADING),
        (httpx.Response(503, json={"state": "failed"}), SpeechEngineState.FAILED),
        (httpx.Response(200, json={"state": "sleeping"}), None),
        (httpx.Response(502, content=b"bad gateway"), None),
    ],
)
async def test_speech_probe_reads_the_state_of_each_server(
    response: httpx.Response, expected: SpeechEngineState | None
) -> None:
    seen: list[httpx.Request] = []

    async def serve(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return response

    probe = HttpSpeechServerProbe(_LINK, transport=httpx.MockTransport(serve))
    stt = await probe.read_state(SpeechServerKind.STT)
    tts = await probe.read_state(SpeechServerKind.TTS)
    await probe.aclose()

    assert (stt, tts) == (expected, expected)
    assert [request.url.port for request in seen] == [_LINK.stt_port, _LINK.tts_port]
    assert {request.url.path for request in seen} == {SPEECH_HEALTH_PATH}


async def test_speech_probe_treats_a_server_that_is_down_as_unknown() -> None:
    async def refuse(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=request)

    probe = HttpSpeechServerProbe(_LINK, transport=httpx.MockTransport(refuse))

    assert await probe.read_state(SpeechServerKind.STT) is None
    await probe.aclose()


async def test_chrome_locator_looks_at_the_configured_file_only(tmp_path: Path) -> None:
    chrome = tmp_path / "chrome.exe"
    settings = BrowserSettings(chrome_path=chrome, _env_file=None)
    # PATH에 Chrome이 있어도, 위치를 적어 두었으면 브라우저 어댑터처럼 그 파일만 봅니다.
    locator = InstalledChromeLocator(
        settings, environment={}, find_on_path=lambda _name: "/usr/bin/google-chrome"
    )

    assert await locator.is_installed() is False
    chrome.write_bytes(b"")
    assert await locator.is_installed() is True


async def test_chrome_locator_finds_the_windows_default_place(tmp_path: Path) -> None:
    settings = BrowserSettings(_env_file=None)
    environment = {"PROGRAMFILES": str(tmp_path)}
    locator = InstalledChromeLocator(
        settings, environment=environment, find_on_path=lambda _name: None
    )

    assert await locator.is_installed() is False
    chrome = tmp_path / "Google" / "Chrome" / "Application" / "chrome.exe"
    chrome.parent.mkdir(parents=True)
    chrome.write_bytes(b"")
    assert await locator.is_installed() is True


async def test_storage_reports_free_space_before_its_root_exists(tmp_path: Path) -> None:
    storage = LocalFileStorage(tmp_path / "not" / "made" / "yet")

    assert await storage.free_bytes() > 0


# ── API ──────────────────────────────────────────────────────


@pytest.fixture
async def session_factory(db_engine: AsyncEngine) -> AsyncIterator[SessionFactory]:
    """첫 설정을 마치지 않았고 대화 자리가 빈 상태에서 시작하고, 끝나면 되돌립니다."""
    factory = create_session_factory(db_engine)

    async def reset() -> None:
        async with session_scope(factory) as session:
            await SettingsRepository(session).delete(SETUP_COMPLETED_SETTING_KEY)
            await ModelsRepository(session).assign_slot(
                OperatingMode.NORMAL, MAIN_MODEL_SLOT, None, budget={}
            )

    await reset()
    yield factory
    await reset()


def _app(
    db_engine: AsyncEngine,
    tmp_path: Path,
    *,
    speech: FakeSpeechProbe | None = None,
    has_chrome: bool = True,
) -> FastAPI:
    return create_app(
        build_test_settings(),
        engine=db_engine,
        storage=LocalFileStorage(tmp_path),
        speech_probe=speech if speech is not None else FakeSpeechProbe({}),
        chrome_locator=FakeChromeLocator(installed=has_chrome),
    )


def _client(app: FastAPI) -> httpx.AsyncClient:
    transport = httpx.ASGITransport(app=app)
    return httpx.AsyncClient(transport=transport, base_url="http://backend.test", headers=_HEADERS)


async def _plug_chat_model(factory: SessionFactory, name: str) -> None:
    """모델 하나를 등록해 일반 모드의 대화 자리에 꽂습니다."""
    async with session_scope(factory) as session:
        models = ModelsRepository(session)
        model = await models.add(
            ModelRow(
                name=name,
                version="1",
                kind=ModelKind.CHAT.value,
                model_format=ModelFormat.GGUF.value,
                quantization="Q4_K_M",
                origin_kind=OriginKind.LOCAL_FILE.value,
                origin_ref="model.gguf",
                size_bytes=2048,
                measurements={},
                status=ModelStatus.AVAILABLE.value,
            )
        )
        await models.assign_slot(OperatingMode.NORMAL, MAIN_MODEL_SLOT, model.id, budget={})


@pytest.mark.db
async def test_setup_starts_unfinished_and_admits_what_it_cannot_see(
    db_engine: AsyncEngine, session_factory: SessionFactory, tmp_path: Path
) -> None:
    speech = FakeSpeechProbe({})
    async with _client(_app(db_engine, tmp_path, speech=speech, has_chrome=False)) as client:
        response = await client.get(_PATH)

    assert response.status_code == 200
    body = response.json()
    assert body["completed_at"] is None
    # 호스트 에이전트가 붙지 않았고 작업 실행기가 GPU를 잰 적이 없습니다.
    assert body["pc"]["os"] == {"state": "unknown", "platform": None, "version": None}
    assert body["pc"]["gpu"]["total_mb"] is None
    assert body["pc"]["gpu"]["budget_mb"] == body["models"]["budget_mb"] > 0
    assert body["pc"]["disk"]["free_bytes"] > 0
    assert body["pc"]["chrome"] == "problem"
    assert body["models"]["chat"] is None
    assert body["models"]["stt"] == {"name": "large-v3-turbo", "state": "stopped"}
    # 음성 합성은 설정을 적지 않아 서버에 묻지도 않습니다.
    assert body["models"]["tts"] == {"name": "CosyVoice2-0.5B", "state": "not_configured"}
    assert speech.asked == [SpeechServerKind.STT]


@pytest.mark.db
async def test_setup_shows_the_chat_model_and_the_speech_server(
    db_engine: AsyncEngine, session_factory: SessionFactory, tmp_path: Path
) -> None:
    name = f"Gemma 4 31B {uuid.uuid4().hex[:8]}"
    await _plug_chat_model(session_factory, name)
    speech = FakeSpeechProbe({SpeechServerKind.STT: SpeechEngineState.LOADING})

    async with _client(_app(db_engine, tmp_path, speech=speech)) as client:
        body = (await client.get(_PATH)).json()

    assert body["pc"]["chrome"] == "ok"
    assert body["models"]["chat"] == {
        "name": name,
        "quantization": "Q4_K_M",
        "size_bytes": 2048,
        "status": "available",
    }
    assert body["models"]["stt"]["state"] == "loading"


@pytest.mark.db
async def test_completing_is_kept_and_keeps_the_first_time(
    db_engine: AsyncEngine, session_factory: SessionFactory, tmp_path: Path
) -> None:
    async with _client(_app(db_engine, tmp_path)) as client:
        first = await client.post(f"{_PATH}/complete")
        again = await client.post(f"{_PATH}/complete")
        read = await client.get(_PATH)

    assert first.status_code == 200
    completed_at = first.json()["completed_at"]
    assert completed_at is not None
    assert again.json()["completed_at"] == completed_at
    assert read.json()["completed_at"] == completed_at


@pytest.mark.db
async def test_completion_answers_without_asking_outside(
    db_engine: AsyncEngine, session_factory: SessionFactory, tmp_path: Path
) -> None:
    speech = FakeSpeechProbe({})
    async with _client(_app(db_engine, tmp_path, speech=speech)) as client:
        before = await client.get(f"{_PATH}/completion")
        asked_before = list(speech.asked)
        completed = await client.post(f"{_PATH}/complete")
        speech.asked.clear()
        after = await client.get(f"{_PATH}/completion")

    assert before.status_code == 200
    assert before.json() == {"completed_at": None}
    assert after.json() == {"completed_at": completed.json()["completed_at"]}
    # 마쳤는지는 DB만 봅니다. 음성 서버가 늦어도 화면을 처음 그리는 일이 밀리지 않습니다.
    assert asked_before == []
    assert speech.asked == []


async def test_setup_needs_the_web_token(tmp_path: Path) -> None:
    # 토큰은 DB에 가기 전에 봅니다. DB가 내려가 있어도 401입니다.
    app = create_app(
        build_test_settings(),
        storage=LocalFileStorage(tmp_path),
        speech_probe=FakeSpeechProbe({}),
        chrome_locator=FakeChromeLocator(installed=True),
    )
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://backend.test") as anonymous:
        assert (await anonymous.get(_PATH)).status_code == 401
        assert (await anonymous.get(f"{_PATH}/completion")).status_code == 401
        assert (await anonymous.post(f"{_PATH}/complete")).status_code == 401
