"""
@file test_host_link_end_to_end.py
@description 실제 백엔드 서버와 호스트 에이전트의 연결(IF-03)을 끝에서 끝까지 확인합니다.
@module tests.integration.test_host_link_end_to_end

백엔드를 이 PC의 빈 포트에 띄우고, 호스트 에이전트의 연결 코드를 실제 WebSocket으로 붙입니다.
DB는 내려가 있는 상태로 둡니다. 연결은 DB 없이도 맺어져야 합니다.
"""

import asyncio
import socket
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from pathlib import Path

import httpx
import pytest
import uvicorn
from fastapi import FastAPI

from agent.__main__ import build_command_executor
from agent.control.document_renderer import LocalDocumentRenderer
from agent.control.local_file_manager import LocalFileManager
from agent.control.ports import RadioKind
from agent.control.subprocess_shell_runner import SubprocessShellRunner
from agent.control.windows_app_controller import build_app_controller
from agent.link.backend_link import BackendLink
from agent.link.websocket_connector import WebSocketConnector
from agent.screen.ports import RawElement, Surface
from agent.tests.app_fakes import START_FRAME, FakeDesktop
from agent.tests.document_files import text_pdf, write_scanned_pdf
from agent.tests.input_fakes import FakeInputDevice
from agent.tests.power_fakes import FakePower
from agent.tests.screen_fakes import DecodedPng, FakeScreen
from agent.tests.settings_fakes import FakeSettings
from agent.tests.text_fakes import FakeTextDevice
from backend.app.core.app import create_app
from backend.app.core.settings import BackendSettings
from backend.app.services.host_control_service import HostCommandFailedError
from backend.app.tools.base import ToolContext, ToolError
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
from shared.domain.tools import RequestChannel
from shared.protocol.host_control import (
    CAPABILITY_CONTROL,
    MediaAction,
    PowerAction,
    ScreenRect,
)
from shared.protocol.host_document import (
    COMMAND_DOCUMENT_RENDER,
    DocumentRenderArguments,
    DocumentRenderData,
)
from shared.protocol.host_input import (
    COMMAND_INPUT_ACT,
    InputActArguments,
    InputActData,
    InputActionKind,
    ScreenPoint,
)
from shared.protocol.host_screen import ElementKind
from shared.protocol.service_token import build_authorization_value
from shared.storage.keys import StorageKey
from shared.storage.local_file_storage import LocalFileStorage

_WEB_TOKEN = "w" * 43
_AGENT_TOKEN = "a" * 43
_LOOPBACK = "127.0.0.1"
_UNUSED_DB_PORT = 1


def _free_port() -> int:
    """지금 비어 있는 포트 하나를 고릅니다."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.bind((_LOOPBACK, 0))
        port: int = probe.getsockname()[1]
    return port


def _build_settings(port: int) -> BackendSettings:
    return BackendSettings(
        app=AppSettings(env=Environment.TEST, _env_file=None),
        logging=LoggingSettings(_env_file=None),
        endpoint=BackendEndpointSettings(host=_LOOPBACK, port=port, _env_file=None),
        database=DatabaseSettings(port=_UNUSED_DB_PORT, password="unused-in-tests", _env_file=None),
        web_link=WebBackendLinkSettings(token=_WEB_TOKEN, _env_file=None),
        agent_link=AgentBackendLinkSettings(token=_AGENT_TOKEN, _env_file=None),
        engine_link=EngineLinkSettings(_env_file=None),
        speech_link=SpeechLinkSettings(_env_file=None),
        voice=VoiceSettings(_env_file=None),
        alarm=AlarmSettings(_env_file=None),
        # 테스트에서는 켤 때의 브리핑을 하지 않습니다(날씨를 물으러 밖으로 나가지 않게).
        briefing=BriefingSettings(enabled=False, _env_file=None),
        schedules=ScheduleClockSettings(_env_file=None),
        tools=ToolGatewaySettings(_env_file=None),
        # 테스트에서는 인터넷에 닿는지 알아보러 밖으로 나가지 않습니다.
        browser=BrowserSettings(connectivity_check_seconds=0, _env_file=None),
        mcp=McpSettings(_env_file=None),
        screen=ScreenSettings(_env_file=None),
        documents=DocumentSettings(_env_file=None),
        feedback=FeedbackSettings(_env_file=None),
        web_endpoint=WebEndpointSettings(_env_file=None),
        upload_link=UploadLinkSettings(_env_file=None),
        storage=StorageSettings(_env_file=None),
        gpu=GpuSettings(_env_file=None),
        backup=BackupSettings(_env_file=None),
        stt=SttEngineSettings(_env_file=None),
        tts=TtsEngineSettings(_env_file=None),
    )


async def _until(condition: Callable[[], bool], timeout_seconds: float = 5.0) -> None:
    """조건이 참이 될 때까지 짧게 기다립니다."""
    async with asyncio.timeout(timeout_seconds):
        while not condition():
            await asyncio.sleep(0.01)


@asynccontextmanager
async def _running_backend(
    settings: BackendSettings, app: FastAPI | None = None
) -> AsyncIterator[None]:
    """백엔드를 실제 서버로 띄우고, 블록을 벗어나면 내립니다."""
    config = uvicorn.Config(
        app if app is not None else create_app(settings),
        host=settings.endpoint.host,
        port=settings.endpoint.port,
        log_config=None,
        lifespan="on",
    )
    server = uvicorn.Server(config)
    task = asyncio.create_task(server.serve())
    try:
        await _until(lambda: server.started)
        yield
    finally:
        server.should_exit = True
        await asyncio.wait_for(task, timeout=10.0)


def _build_link(
    settings: BackendSettings, token: str, capabilities: list[str] | None = None
) -> BackendLink:
    return BackendLink(
        WebSocketConnector(open_timeout_seconds=2.0),
        settings.endpoint.ws_base_url,
        token,
        heartbeat_seconds=0.05,
        reconnect_min_seconds=0.05,
        reconnect_max_seconds=0.2,
        capabilities=capabilities,
    )


async def _host_agent_state(settings: BackendSettings) -> str:
    """웹 서버가 하듯 서비스 토큰을 붙여 준비 상태를 묻고 호스트 에이전트의 상태를 돌려줍니다."""
    headers = {"Authorization": build_authorization_value(_WEB_TOKEN)}
    async with httpx.AsyncClient(
        base_url=settings.endpoint.http_base_url, trust_env=False
    ) as client:
        response = await client.get("/health/ready", headers=headers)
    state: str = response.json()["host_agent"]
    return state


async def test_agent_connects_and_backend_reports_it() -> None:
    settings = _build_settings(_free_port())
    link = _build_link(settings, _AGENT_TOKEN)
    stop_event = asyncio.Event()

    async with _running_backend(settings):
        assert await _host_agent_state(settings) == "down"

        link_task = asyncio.create_task(link.run(stop_event))
        try:
            await _until(lambda: link.is_connected)
            assert await _host_agent_state(settings) == "ok"

            # ping과 pong이 몇 번 오가도 연결이 유지됩니다.
            await asyncio.sleep(0.2)
            assert link.is_connected
        finally:
            stop_event.set()
            await asyncio.wait_for(link_task, timeout=5.0)

        # 호스트 에이전트가 끝나면 백엔드가 연결이 없다고 답합니다.
        await asyncio.sleep(0.1)
        assert await _host_agent_state(settings) == "down"


async def test_agent_reconnects_after_backend_restart() -> None:
    settings = _build_settings(_free_port())
    link = _build_link(settings, _AGENT_TOKEN)
    stop_event = asyncio.Event()
    link_task = asyncio.create_task(link.run(stop_event))

    try:
        async with _running_backend(settings):
            await _until(lambda: link.is_connected)

        # 백엔드가 내려가면 연결이 끊깁니다.
        await _until(lambda: not link.is_connected)

        # 백엔드가 다시 뜨면 사람이 손대지 않아도 다시 붙습니다(PW-07).
        async with _running_backend(settings):
            await _until(lambda: link.is_connected)
    finally:
        stop_event.set()
        await asyncio.wait_for(link_task, timeout=5.0)


async def test_agent_with_wrong_token_is_refused() -> None:
    settings = _build_settings(_free_port())
    link = _build_link(settings, "x" * 43)
    stop_event = asyncio.Event()

    async with _running_backend(settings):
        link_task = asyncio.create_task(link.run(stop_event))
        try:
            await asyncio.sleep(0.3)
            assert not link.is_connected
            assert await _host_agent_state(settings) == "down"
        finally:
            stop_event.set()
            await asyncio.wait_for(link_task, timeout=5.0)


async def test_backend_reads_the_pc_status_through_the_agent() -> None:
    settings = _build_settings(_free_port())
    app = create_app(settings)
    link = _build_link(settings, _AGENT_TOKEN, [CAPABILITY_CONTROL])
    executor = build_command_executor(link)
    stop_event = asyncio.Event()
    context = ToolContext(
        turn_id="t1", conversation_id=None, channel=RequestChannel.SCREEN, now=datetime.now(UTC)
    )

    async with _running_backend(settings, app):
        link_task = asyncio.create_task(link.run(stop_event))
        try:
            await _until(lambda: link.is_connected)
            tool = app.state.tool_registry.get("get_system_status")
            assert tool is not None

            # 백엔드의 도구가 실제 연결을 지나 호스트 에이전트에 시키고, 이 PC의 실제 값을 받습니다(PC-05).
            output = await tool.run({"process_limit": 3}, context)
        finally:
            stop_event.set()
            await asyncio.wait_for(link_task, timeout=5.0)
            await executor.aclose()

    # 첫 줄은 답하는 법, 둘째 줄은 한 줄 요약이고 그 뒤에 값이 이어집니다.
    assert "\n[요약] CPU " in output.text
    assert "\nCPU: " in output.text
    assert "[메모리를 많이 쓰는 프로그램]\n1. " in output.text


async def test_backend_works_on_real_files_through_the_agent(tmp_path: Path) -> None:
    home = tmp_path / "home"
    home.mkdir()
    trashed: list[Path] = []
    files = LocalFileManager(home=home, opener=lambda _path: None, trash=trashed.append)
    settings = _build_settings(_free_port())
    app = create_app(settings)
    link = _build_link(settings, _AGENT_TOKEN, [CAPABILITY_CONTROL])
    executor = build_command_executor(link, files=files)
    stop_event = asyncio.Event()
    context = ToolContext(
        turn_id="t1", conversation_id=None, channel=RequestChannel.SCREEN, now=datetime.now(UTC)
    )
    registry = app.state.tool_registry

    async with _running_backend(settings, app):
        link_task = asyncio.create_task(link.run(stop_event))
        try:
            await _until(lambda: link.is_connected)

            # 백엔드의 도구가 실제 연결을 지나 호스트 에이전트에 시키고, 실제 파일이 바뀝니다(PC-02).
            await registry.get("create_folder").run({"path": "~/여행"}, context)
            await registry.get("create_text_file").run(
                {"path": "~/메모.txt", "text": "여권"}, context
            )
            moved = await registry.get("move_path").run(
                {"source": "~/메모.txt", "destination": "~/여행"}, context
            )
            found = await registry.get("find_files").run({"query": "메모"}, context)
            summary = await registry.get("delete_path").summarize({"path": "~/여행"})
            deleted = await registry.get("delete_path").run({"path": "~/여행"}, context)
            with pytest.raises(ToolError, match="바꾸지 않습니다"):
                await registry.get("create_folder").run({"path": "/etc/friday-test"}, context)
        finally:
            stop_event.set()
            await asyncio.wait_for(link_task, timeout=5.0)
            await executor.aclose()

    note = home.resolve() / "여행" / "메모.txt"
    assert note.read_text(encoding="utf-8") == "여권"
    assert moved.text == f"옮겼습니다: {note} (파일 1개)"
    assert f"1. {note} (6B, 바뀐 때 " in found.text
    assert summary.target == str(note.parent)
    assert (
        summary.impact
        == "폴더와 그 안의 파일 1개를 휴지통으로 옮깁니다. 휴지통에서 되살릴 수 있습니다."
    )
    assert deleted.text == f"휴지통으로 옮겼습니다: {note.parent} (파일 1개)"
    assert trashed == [note.parent]


async def test_backend_reads_real_documents_through_the_agent(tmp_path: Path) -> None:
    home = tmp_path / "home"
    home.mkdir()
    first_page = ("FRIDAY service contract 2026", "Total amount 1,250,000 KRW per year")
    second_page = ("Both parties signed this contract in Seoul on 2026-12-06",)
    (home / "contract.pdf").write_bytes(text_pdf([first_page, second_page]))
    write_scanned_pdf(home / "scan.pdf", ["scanned page"])
    settings = _build_settings(_free_port())
    app = create_app(settings)
    link = _build_link(settings, _AGENT_TOKEN, [CAPABILITY_CONTROL])
    executor = build_command_executor(link, documents=LocalDocumentRenderer(home=home))
    stop_event = asyncio.Event()
    context = ToolContext(
        turn_id="t1", conversation_id=None, channel=RequestChannel.SCREEN, now=datetime.now(UTC)
    )
    registry = app.state.tool_registry

    async with _running_backend(settings, app):
        link_task = asyncio.create_task(link.run(stop_event))
        try:
            await _until(lambda: link.is_connected)

            # 글 층이 있는 PDF는 백엔드의 도구가 실제 연결을 지나 쪽마다 글로 받습니다(VI-03).
            read = await registry.get("read_document").run({"path": "~/contract.pdf"}, context)
            # 스캔한 쪽은 그림으로 건너옵니다. 그림을 읽을 모델이 없어 도구는 그 까닭을 알립니다.
            scanned = await app.state.host_control_service.run(
                COMMAND_DOCUMENT_RENDER,
                DocumentRenderArguments(path="~/scan.pdf", max_long_side=800),
                DocumentRenderData,
                timeout_seconds=10.0,
            )
            with pytest.raises(ToolError, match="글이 그림으로만 들어 있는데"):
                await registry.get("read_document").run({"path": "~/scan.pdf"}, context)
            with pytest.raises(ToolError, match="찾을 수 없습니다"):
                await registry.get("read_document").run({"path": "~/none.pdf"}, context)
        finally:
            stop_event.set()
            await asyncio.wait_for(link_task, timeout=5.0)
            await executor.aclose()

    assert read.text == (
        "[파일에서 읽은 내용: contract.pdf] 전체 2쪽\n"
        "── 1쪽 ──\n" + "\n".join(first_page) + "\n"
        "── 2쪽 ──\n" + second_page[0]
    )
    assert scanned.text == ""
    assert scanned.image is not None
    picture = DecodedPng(scanned.image)
    assert max(picture.width, picture.height) == 800
    assert (scanned.image_width, scanned.image_height) == (picture.width, picture.height)


async def test_backend_runs_a_real_shell_command_through_the_agent(tmp_path: Path) -> None:
    settings = _build_settings(_free_port())
    app = create_app(settings)
    link = _build_link(settings, _AGENT_TOKEN, [CAPABILITY_CONTROL])
    executor = build_command_executor(link, shell=SubprocessShellRunner(home=tmp_path))
    stop_event = asyncio.Event()
    context = ToolContext(
        turn_id="t1", conversation_id=None, channel=RequestChannel.SCREEN, now=datetime.now(UTC)
    )

    async with _running_backend(settings, app):
        link_task = asyncio.create_task(link.run(stop_event))
        try:
            await _until(lambda: link.is_connected)
            tool = app.state.tool_registry.get("run_shell_command")
            assert tool is not None

            # 백엔드의 도구가 실제 연결을 지나 호스트 에이전트의 실제 셸에서 명령을 돌립니다(PC-04).
            output = await tool.run(
                {"command": "echo 안녕; echo 문제 >&2; exit 4", "purpose": "시험"}, context
            )
        finally:
            stop_event.set()
            await asyncio.wait_for(link_task, timeout=5.0)
            await executor.aclose()

    assert f"[셸] sh · [폴더] {tmp_path} · " in output.text
    assert output.text.endswith("종료 코드 4\n\n[출력]\n안녕\n\n[오류 출력]\n문제")
    assert output.summary is not None
    assert output.summary.startswith("종료 코드 4 · ")


class _FakeMediaKeys:
    """누른 미디어 키를 적어 두는 가짜 구현."""

    def __init__(self, pressed: list[MediaAction]) -> None:
        self._pressed = pressed

    def press(self, action: MediaAction) -> None:
        self._pressed.append(action)


async def test_backend_opens_and_closes_programs_through_the_agent() -> None:
    settings = _build_settings(_free_port())
    app = create_app(settings)
    link = _build_link(settings, _AGENT_TOKEN, [CAPABILITY_CONTROL])
    desktop = FakeDesktop()
    pressed: list[MediaAction] = []
    executor = build_command_executor(link, apps=desktop, media=_FakeMediaKeys(pressed))
    stop_event = asyncio.Event()
    context = ToolContext(
        turn_id="t1", conversation_id=None, channel=RequestChannel.SCREEN, now=datetime.now(UTC)
    )

    async with _running_backend(settings, app):
        link_task = asyncio.create_task(link.run(stop_event))
        try:
            await _until(lambda: link.is_connected)
            registry = app.state.tool_registry

            # 백엔드의 도구가 실제 연결을 지나 호스트 에이전트의 프로그램 관리에 닿습니다(PC-01).
            opened = await registry.get("open_program").run({"name": "크롬"}, context)
            listed = await registry.get("list_programs").run({}, context)
            placed = await registry.get("arrange_window").run(
                {"name": "워드", "placement": "right"}, context
            )
            played = await registry.get("control_media").run({"action": "next"}, context)
            closed = await registry.get("close_program").run({"name": "메모장"}, context)
            missing = await registry.get("switch_to_program").run({"name": "메모장"}, context)
        finally:
            stop_event.set()
            await asyncio.wait_for(link_task, timeout=5.0)
            await executor.aclose()

    # 이미 떠 있는 프로그램은 새로 열지 않고 그 창을 앞으로 가져온 것을 알립니다.
    assert opened.text == (
        '크롬은(는) 이미 떠 있어 새로 열지 않고 "뉴스 - Chrome" 창을 맨 앞으로 가져왔습니다.'
    )
    assert desktop.launched == []
    assert '1. chrome.exe: "뉴스 - Chrome", 창 2개 (지금 쓰는 창)' in listed.text
    # 창 배치(PC-07)와 미디어(PC-08)도 같은 길을 지납니다.
    assert placed.text == "화면의 오른쪽 절반에 놓았습니다: WINWORD.EXE"
    assert desktop.moves == [(21, ScreenRect(left=960, top=0, width=960, height=1040))]
    assert played.text.startswith("다음 키를 눌렀습니다.")
    assert pressed == [MediaAction.NEXT]
    assert closed.text == "닫았습니다: Notepad.exe (창 1개)"
    assert missing.is_error
    assert desktop.asked_to_close == [31]


async def test_backend_reads_and_changes_system_settings_through_the_agent() -> None:
    settings = _build_settings(_free_port())
    app = create_app(settings)
    link = _build_link(settings, _AGENT_TOKEN, [CAPABILITY_CONTROL])
    system = FakeSettings()
    system.muted = True
    system.light = None
    executor = build_command_executor(link, settings=system)
    stop_event = asyncio.Event()
    context = ToolContext(
        turn_id="t1", conversation_id=None, channel=RequestChannel.SCREEN, now=datetime.now(UTC)
    )

    async with _running_backend(settings, app):
        link_task = asyncio.create_task(link.run(stop_event))
        try:
            await _until(lambda: link.is_connected)
            registry = app.state.tool_registry
            change = registry.get("change_system_setting")

            # 백엔드의 도구가 실제 연결을 지나 호스트 에이전트의 시스템 설정에 닿습니다(PC-03).
            before = await registry.get("get_system_settings").run({}, context)
            louder = await change.run({"setting": "volume", "change": 15}, context)
            wifi_off = await change.run({"setting": "wifi", "on": False}, context)
            # 밝기를 바꿀 수 없는 모니터에서는 한 척하지 않고 까닭을 알립니다.
            with pytest.raises(ToolError, match="모니터의 단추로 바꿔야 합니다"):
                await change.run({"setting": "brightness", "level": 50}, context)
        finally:
            stop_event.set()
            await asyncio.wait_for(link_task, timeout=5.0)
            await executor.aclose()

    assert "음량: 40% (음소거)" in before.text
    assert "화면 밝기: 알 수 없음" in before.text
    assert louder.text == "음량을 40%에서 55%로 바꿨습니다. 음소거도 풀었습니다."
    assert (system.level, system.muted) == (55, False)
    assert wifi_off.text == "Wi-Fi를 껐습니다."
    assert system.radio_writes == [(RadioKind.WIFI, False)]


async def test_backend_locks_and_shuts_down_through_the_agent() -> None:
    settings = _build_settings(_free_port())
    app = create_app(settings)
    link = _build_link(settings, _AGENT_TOKEN, [CAPABILITY_CONTROL])
    system = FakePower()
    system.unsupported = {PowerAction.HIBERNATE}
    executor = build_command_executor(
        link, apps=FakeDesktop(), power=system, power_grace_seconds=0.2
    )
    stop_event = asyncio.Event()
    context = ToolContext(
        turn_id="t1", conversation_id=None, channel=RequestChannel.SCREEN, now=datetime.now(UTC)
    )

    async with _running_backend(settings, app):
        link_task = asyncio.create_task(link.run(stop_event))
        try:
            await _until(lambda: link.is_connected)
            tool = app.state.tool_registry.get("control_power")

            # 백엔드의 도구가 실제 연결을 지나 호스트 에이전트의 전원 제어에 닿습니다(PW-01).
            locked = await tool.run({"action": "lock"}, context)
            # 끄기 전에 열려 있는 프로그램을 알아봐 승인 내용에 적습니다(PW-06).
            asked = await tool.summarize({"action": "shutdown"})
            accepted = await tool.run({"action": "shutdown"}, context)
            # 답이 먼저 오고, 틈이 지난 뒤에 실제로 합니다.
            done_at_answer = list(system.performed)
            await _until(lambda: PowerAction.SHUTDOWN in system.performed)
            # 최대 절전이 꺼진 PC에서는 한 척하지 않고 까닭을 알립니다.
            with pytest.raises(ToolError, match="최대 절전을 쓸 수 없습니다"):
                await tool.run({"action": "hibernate"}, context)
        finally:
            stop_event.set()
            await asyncio.wait_for(link_task, timeout=5.0)
            await executor.aclose()

    assert locked.text == "화면을 잠갔습니다."
    assert asked.title == "PC 종료"
    assert asked.impact is not None
    assert asked.impact.startswith(
        "열려 있는 프로그램 5개(뉴스 - Chrome, 보고서.docx - Word, 제목 없음 - 메모장 외 2개)"
    )
    assert accepted.text.startswith("곧 PC를 끕니다.")
    assert done_at_answer == [PowerAction.LOCK]
    assert system.performed == [PowerAction.LOCK, PowerAction.SHUTDOWN]


async def test_backend_types_and_uses_the_clipboard_through_the_agent() -> None:
    settings = _build_settings(_free_port())
    app = create_app(settings)
    link = _build_link(settings, _AGENT_TOKEN, [CAPABILITY_CONTROL])
    device = FakeTextDevice()
    device.clipboard = "복사해 둔 주소"
    executor = build_command_executor(link, apps=FakeDesktop(), text=device)
    stop_event = asyncio.Event()
    context = ToolContext(
        turn_id="t1", conversation_id=None, channel=RequestChannel.SCREEN, now=datetime.now(UTC)
    )

    async with _running_backend(settings, app):
        link_task = asyncio.create_task(link.run(stop_event))
        try:
            await _until(lambda: link.is_connected)
            registry = app.state.tool_registry

            # 백엔드의 도구가 실제 연결을 지나 호스트 에이전트의 받아 적기와 클립보드에 닿습니다(PC-09).
            typed = await registry.get("type_text").run({"text": "내일 회의는 3시"}, context)
            read = await registry.get("read_clipboard").run({}, context)
            copied = await registry.get("write_clipboard").run({"text": "새 글"}, context)
        finally:
            stop_event.set()
            await asyncio.wait_for(link_task, timeout=5.0)
            await executor.aclose()

    assert typed.text.startswith('"뉴스 - Chrome" 창에 9자를 적었습니다.')
    assert device.typed == ["내일 회의는 3시"]
    assert read.text == "[클립보드의 글]\n복사해 둔 주소"
    assert copied.text.startswith("클립보드에 3자를 넣었습니다.")
    assert device.clipboard == "새 글"


async def test_backend_shoots_the_screen_through_the_agent(tmp_path: Path) -> None:
    settings = _build_settings(_free_port())
    storage = LocalFileStorage(tmp_path)
    app = create_app(settings, storage=storage)
    link = _build_link(settings, _AGENT_TOKEN, [CAPABILITY_CONTROL])
    desktop = FakeDesktop()
    screen = FakeScreen()
    # 프라이데이의 창이 맨 앞에 있고, 그 뒤의 크롬이 사용자가 쓰던 창입니다.
    screen.shown = [
        Surface(handle=1, pid=900, rect=START_FRAME, title="FRIDAY"),
        Surface(handle=11, pid=100, rect=START_FRAME, title="뉴스 - Chrome"),
    ]
    screen.grays = {1: 5, 11: 120}
    screen.elements[11] = [
        RawElement(
            kind=ElementKind.BUTTON,
            name="뒤로",
            rect=ScreenRect(left=110, top=105, width=80, height=30),
        )
    ]
    executor = build_command_executor(
        link, apps=desktop, grabber=screen, elements=screen, own_window_titles=["FRIDAY"]
    )
    stop_event = asyncio.Event()

    async with _running_backend(settings, app):
        link_task = asyncio.create_task(link.run(stop_event))
        try:
            await _until(lambda: link.is_connected)

            # 백엔드의 화면 서비스가 실제 연결을 지나 호스트 에이전트의 화면 캡처에 닿습니다(VI-01, VI-02).
            shot = await app.state.screen_service.shoot(long_side=400, with_elements=True)
        finally:
            stop_event.set()
            await asyncio.wait_for(link_task, timeout=5.0)
            await executor.aclose()

    assert shot.data.window_title == "뉴스 - Chrome"
    assert shot.data.rect == START_FRAME
    assert (shot.data.image_width, shot.data.image_height) == (400, 300)
    assert [(item.number, item.kind, item.name) for item in shot.data.elements] == [
        (1, ElementKind.BUTTON, "뒤로")
    ]
    assert shot.data.without_own_windows is True
    # 그림은 연결을 지나도 그대로이고, Data Storage에 남습니다.
    picture = DecodedPng(shot.data.image)
    assert picture.rgb(200, 150) == (120, 120, 120)
    assert shot.storage_key == "captures/screen/0000.png"
    assert await storage.read_bytes(StorageKey.parse(shot.storage_key)) == shot.data.image


async def test_backend_clicks_and_types_through_the_agents_input_exit() -> None:
    settings = _build_settings(_free_port())
    app = create_app(settings)
    link = _build_link(settings, _AGENT_TOKEN, [CAPABILITY_CONTROL])
    desktop = FakeDesktop()
    screen = FakeScreen()
    pointer = FakeInputDevice()
    typist = FakeTextDevice()
    # 크롬이 사용자가 쓰던 창이고, 그 오른쪽 아래에 프라이데이의 창이 겹쳐 떠 있습니다.
    friday_rect = ScreenRect(left=700, top=500, width=200, height=200)
    screen.shown = [
        Surface(handle=1, pid=900, rect=friday_rect, title="FRIDAY"),
        Surface(handle=11, pid=100, rect=START_FRAME, title="뉴스 - Chrome"),
    ]
    executor = build_command_executor(
        link,
        apps=desktop,
        text=typist,
        pointer=pointer,
        grabber=screen,
        elements=screen,
        own_window_titles=["FRIDAY"],
    )
    stop_event = asyncio.Event()
    control = app.state.host_control_service

    async def act(arguments: InputActArguments) -> InputActData:
        result: InputActData = await control.run(
            COMMAND_INPUT_ACT, arguments, InputActData, timeout_seconds=5.0
        )
        return result

    async with _running_backend(settings, app):
        link_task = asyncio.create_task(link.run(stop_event))
        try:
            await _until(lambda: link.is_connected)

            # 백엔드가 시킨 동작이 실제 연결을 지나 호스트 에이전트의 입력 출구로 나갑니다(PC-06, PRE-01).
            clicked = await act(
                InputActArguments(
                    kind=InputActionKind.CLICK, point=ScreenPoint(x=150, y=150), bounds=START_FRAME
                )
            )
            await act(InputActArguments(kind=InputActionKind.TYPE, text="검색어"))
            await act(InputActArguments(kind=InputActionKind.KEYS, keys=["ctrl", "a"]))
            # 프라이데이의 창이 덮은 자리는 다루기로 한 창 안이어도 누르지 않습니다.
            with pytest.raises(HostCommandFailedError) as refused:
                await act(
                    InputActArguments(
                        kind=InputActionKind.CLICK,
                        point=ScreenPoint(x=750, y=550),
                        bounds=START_FRAME,
                    )
                )
        finally:
            stop_event.set()
            await asyncio.wait_for(link_task, timeout=5.0)
            await executor.aclose()

    assert (clicked.app_name, clicked.window_title) == ("chrome.exe", "뉴스 - Chrome")
    assert clicked.rect == START_FRAME
    assert pointer.events == [
        ("move", 150, 150),
        ("press", "left"),
        ("release", "left"),
        ("key_down", "ctrl"),
        ("key_down", "a"),
        ("key_up", "a"),
        ("key_up", "ctrl"),
    ]
    assert typist.typed == ["검색어"]
    assert "프라이데이의 창" in refused.value.detail


async def test_program_commands_are_refused_where_the_agent_cannot_do_them() -> None:
    if build_app_controller() is not None:
        pytest.skip("이 운영체제에는 프로그램을 다루는 구현이 있습니다.")
    settings = _build_settings(_free_port())
    app = create_app(settings)
    link = _build_link(settings, _AGENT_TOKEN, [CAPABILITY_CONTROL])
    executor = build_command_executor(link)
    stop_event = asyncio.Event()
    context = ToolContext(
        turn_id="t1", conversation_id=None, channel=RequestChannel.SCREEN, now=datetime.now(UTC)
    )

    async with _running_backend(settings, app):
        link_task = asyncio.create_task(link.run(stop_event))
        try:
            await _until(lambda: link.is_connected)
            tool = app.state.tool_registry.get("open_program")

            # 프로그램을 다루는 구현이 없는 운영체제에서는 한 척하지 않고 못 한다고 답합니다.
            with pytest.raises(ToolError, match="호스트 에이전트가 할 수 없는 명령입니다"):
                await tool.run({"name": "크롬"}, context)
        finally:
            stop_event.set()
            await asyncio.wait_for(link_task, timeout=5.0)
            await executor.aclose()
