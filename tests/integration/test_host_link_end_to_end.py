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
from agent.control.local_file_manager import LocalFileManager
from agent.control.ports import AppWindow, InstalledApp
from agent.control.subprocess_shell_runner import SubprocessShellRunner
from agent.control.windows_app_controller import build_app_controller
from agent.link.backend_link import BackendLink
from agent.link.websocket_connector import WebSocketConnector
from backend.app.core.app import create_app
from backend.app.core.settings import BackendSettings
from backend.app.tools.base import ToolContext, ToolError
from shared.config.settings import (
    AgentBackendLinkSettings,
    AppSettings,
    BackendEndpointSettings,
    BrowserSettings,
    DatabaseSettings,
    EngineLinkSettings,
    Environment,
    GpuSettings,
    LoggingSettings,
    SpeechLinkSettings,
    StorageSettings,
    ToolGatewaySettings,
    UploadLinkSettings,
    VoiceSettings,
    WebBackendLinkSettings,
    WebEndpointSettings,
)
from shared.domain.tools import RequestChannel
from shared.protocol.host_control import CAPABILITY_CONTROL
from shared.protocol.service_token import build_authorization_value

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
        tools=ToolGatewaySettings(_env_file=None),
        # 테스트에서는 인터넷에 닿는지 알아보러 밖으로 나가지 않습니다.
        browser=BrowserSettings(connectivity_check_seconds=0, _env_file=None),
        web_endpoint=WebEndpointSettings(_env_file=None),
        upload_link=UploadLinkSettings(_env_file=None),
        storage=StorageSettings(_env_file=None),
        gpu=GpuSettings(_env_file=None),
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

    assert output.text.startswith("CPU: ")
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


class _FakeDesktop:
    """설치 목록과 떠 있는 창을 흉내 내는 가짜 운영체제. 실제 프로그램은 건드리지 않습니다."""

    def __init__(self) -> None:
        self.launched: list[str] = []
        self.open = [AppWindow(11, 100, "Notepad.exe", "제목 없음 - 메모장", is_foreground=True)]

    def installed(self) -> list[InstalledApp]:
        return [InstalledApp("Google Chrome", "chrome"), InstalledApp("메모장", "notepad")]

    def launch(self, app: InstalledApp) -> None:
        self.launched.append(app.launch_id)

    def windows(self) -> list[AppWindow]:
        return list(self.open)

    def focus(self, window: AppWindow) -> bool:
        return True

    def request_close(self, window: AppWindow) -> None:
        self.open = [other for other in self.open if other.handle != window.handle]

    def kill(self, pid: int) -> None:
        self.open = [other for other in self.open if other.pid != pid]


async def test_backend_opens_and_closes_programs_through_the_agent() -> None:
    settings = _build_settings(_free_port())
    app = create_app(settings)
    link = _build_link(settings, _AGENT_TOKEN, [CAPABILITY_CONTROL])
    desktop = _FakeDesktop()
    executor = build_command_executor(link, apps=desktop)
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
            closed = await registry.get("close_program").run({"name": "메모장"}, context)
            missing = await registry.get("switch_to_program").run({"name": "메모장"}, context)
        finally:
            stop_event.set()
            await asyncio.wait_for(link_task, timeout=5.0)
            await executor.aclose()

    assert opened.text == "실행했습니다: Google Chrome"
    assert desktop.launched == ["chrome"]
    assert listed.text.endswith('1. Notepad.exe: "제목 없음 - 메모장" (지금 쓰는 창)')
    assert closed.text == "닫았습니다: Notepad.exe (창 1개)"
    assert missing.is_error
    assert desktop.open == []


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
