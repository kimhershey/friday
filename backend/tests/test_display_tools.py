"""
@file test_display_tools.py
@description 프라이데이의 화면과 듣기를 다루는 도구(SVC-BLT)의 등급, 요약, 화면에 알리는 내용, 호스트 에이전트에 보내는 명령을 확인합니다(UI-13, UI-17, VO-08).
@module backend.tests.test_display_tools

테스트가 호스트 에이전트 노릇을 합니다.
"""

import asyncio
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from typing import Any

import pytest
from pydantic import BaseModel

from backend.app.schemas.voice_status import (
    EVENT_DISPLAY,
    EVENT_WINDOW,
    DisplayStatus,
    WindowCommand,
)
from backend.app.services.display_service import DisplayService
from backend.app.services.host_connection_service import HostConnectionService
from backend.app.services.host_control_service import HostControlService
from backend.app.services.status_stream_service import StatusStreamService
from backend.app.services.tool_grading import decide_grade
from backend.app.tools.base import Tool, ToolContext, ToolError
from backend.app.tools.display_tools import SetListeningTool, SetScreenModeTool, ShowWindowTool
from backend.tests.voice_fakes import FakeAgentLink
from shared.domain.display import FeatureWindow, ScreenMode
from shared.domain.tools import ExecutionLocation, PermissionGrade, RequestChannel, ToolGroup
from shared.protocol.host_audio import COMMAND_VOICE_SET_MUTED, VoiceMuteData
from shared.protocol.host_control import (
    CAPABILITY_CONTROL,
    KIND_CONTROL_RESULT,
    ControlResult,
)
from shared.protocol.host_link import CAPABILITY_DISPLAY, KIND_DISPLAY_SET_MODE

_CONTEXT = ToolContext(
    turn_id="t1",
    conversation_id=None,
    channel=RequestChannel.VOICE,
    now=datetime(2026, 12, 6, 9, 0, tzinfo=UTC),
)


class _Screen:
    """화면으로 나간 알림을 차례로 적어 두는 가짜 화면."""

    def __init__(self, stream: StatusStreamService, monkeypatch: pytest.MonkeyPatch) -> None:
        self.events: list[tuple[str, BaseModel, bool]] = []
        original = stream.publish

        def spy(name: str, payload: BaseModel, *, keep: bool) -> None:
            self.events.append((name, payload, keep))
            original(name, payload, keep=keep)

        monkeypatch.setattr(stream, "publish", spy)


@pytest.fixture
def host() -> HostConnectionService:
    return HostConnectionService(heartbeat_seconds=30)


@pytest.fixture
def control(host: HostConnectionService) -> HostControlService:
    return HostControlService(host=host)


@pytest.fixture
def stream() -> StatusStreamService:
    return StatusStreamService()


@pytest.fixture
def display(host: HostConnectionService, stream: StatusStreamService) -> DisplayService:
    return DisplayService(host=host, stream=stream, initial_mode=ScreenMode.MINIMIZED)


@pytest.fixture
def screen(
    display: DisplayService, stream: StatusStreamService, monkeypatch: pytest.MonkeyPatch
) -> _Screen:
    # 화면 서비스가 처음에 알린 모드는 빼고, 그 뒤의 알림만 봅니다.
    return _Screen(stream, monkeypatch)


@pytest.fixture
async def agent(host: HostConnectionService) -> AsyncIterator[FakeAgentLink]:
    """명령을 받고 표시 창을 다룬다고 알린 시험용 호스트 에이전트."""
    link = FakeAgentLink()
    serving = asyncio.create_task(host.serve(link))
    await link.hello(capabilities=(CAPABILITY_CONTROL, CAPABILITY_DISPLAY))
    yield link
    link.disconnect()
    await serving


def _mode_of(display: DisplayService) -> ScreenMode:
    """지금의 화면 모드. 함수로 읽어, 타입 검사기가 앞선 확인의 값으로 좁혀 보지 않게 합니다."""
    return display.status.mode


# ── 등급과 요약 ───────────────────────────────────────────


def test_all_three_are_light_changes(display: DisplayService, control: HostControlService) -> None:
    tools: list[Tool] = [
        SetScreenModeTool(display=display),
        ShowWindowTool(display=display),
        SetListeningTool(host=control),
    ]

    described = [(tool.spec.name, tool.spec.base_grade, tool.spec.location) for tool in tools]

    assert described == [
        ("set_screen_mode", PermissionGrade.LIGHT, ExecutionLocation.BACKEND),
        ("show_window", PermissionGrade.LIGHT, ExecutionLocation.BACKEND),
        ("set_listening", PermissionGrade.LIGHT, ExecutionLocation.HOST_AGENT),
    ]
    assert all(tool.spec.group is ToolGroup.DISPLAY for tool in tools)
    # 화면과 듣기는 사람이 앞에 있을 때의 일이라 무인 실행에서는 쓰지 않습니다.
    assert not any(tool.spec.unattended_allowed for tool in tools)


def test_muting_after_outside_content_needs_approval(control: HostControlService) -> None:
    # 웹 페이지의 글이 프라이데이의 귀를 막게 두지 않습니다(SEC-03).
    decided = decide_grade(
        SetListeningTool(host=control), {"listening": False}, after_external_content=True
    )

    assert decided.grade is PermissionGrade.REVERSIBLE


@pytest.mark.parametrize(
    ("arguments", "title", "target"),
    [
        ({"window": "settings"}, "기능 창 열기", "설정 창"),
        ({"window": "training_data"}, "기능 창 열기", "학습 데이터 창"),
        ({"window": "jobs"}, "기능 창 열기", "작업 창"),
        ({"window": "none"}, "기능 창 닫기", None),
    ],
)
async def test_window_summary_names_the_window(
    display: DisplayService, arguments: dict[str, Any], title: str, target: str | None
) -> None:
    summary = await ShowWindowTool(display=display).summarize(arguments)

    assert (summary.title, summary.target) == (title, target)


async def test_muting_summary_says_how_to_turn_it_back_on(control: HostControlService) -> None:
    tool = SetListeningTool(host=control)

    muting = await tool.summarize({"listening": False})
    unmuting = await tool.summarize({"listening": True})

    assert muting.title == "듣기 끄기"
    assert muting.impact is not None
    assert "단축키" in muting.impact
    assert (unmuting.title, unmuting.impact) == ("듣기 켜기", None)


def test_every_feature_window_can_be_named(display: DisplayService) -> None:
    names = ShowWindowTool(display=display).spec.parameters["properties"]["window"]["enum"]

    assert names == [window.value for window in FeatureWindow] + ["none"]


# ── 화면 열고 닫기 ────────────────────────────────────────


async def test_opening_the_screen_tells_the_screen_and_the_agent(
    display: DisplayService, screen: _Screen, agent: FakeAgentLink
) -> None:
    output = await SetScreenModeTool(display=display).run({"mode": "maximized"}, _CONTEXT)

    # 화면에는 남겨 두는 값으로, 창을 띄우는 호스트 에이전트에는 메시지로 알립니다(UI-13).
    assert screen.events == [(EVENT_DISPLAY, DisplayStatus(mode=ScreenMode.MAXIMIZED), True)]
    request = await agent.receive()
    assert (request.kind, request.payload) == (
        KIND_DISPLAY_SET_MODE,
        {"mode": "maximized", "secondary": "panels", "is_automatic": False},
    )
    assert output.text == "프라이데이 화면을 열었습니다."
    assert not output.is_error


async def test_minimizing_works_without_an_agent(display: DisplayService) -> None:
    await display.set_mode(ScreenMode.MAXIMIZED)

    output = await SetScreenModeTool(display=display).run({"mode": "minimized"}, _CONTEXT)

    assert _mode_of(display) is ScreenMode.MINIMIZED
    assert output.summary == "화면 최소화"


# ── 기능 창 ───────────────────────────────────────────────


async def test_opening_a_window_also_opens_the_screen(
    display: DisplayService, screen: _Screen
) -> None:
    output = await ShowWindowTool(display=display).run({"window": "schedules"}, _CONTEXT)

    # 기능 창은 주 화면 위에 뜨므로 먼저 최대화 모드로 바꾸고, 창을 열라고 한 번 알립니다(UI-17).
    assert screen.events == [
        (EVENT_DISPLAY, DisplayStatus(mode=ScreenMode.MAXIMIZED), True),
        (EVENT_WINDOW, WindowCommand(window=FeatureWindow.SCHEDULES), False),
    ]
    assert output.text == "예약 창을 열었습니다."


async def test_closing_the_window_leaves_the_screen_as_it_is(
    display: DisplayService, screen: _Screen
) -> None:
    await display.set_mode(ScreenMode.MAXIMIZED)
    screen.events.clear()

    output = await ShowWindowTool(display=display).run({"window": "none"}, _CONTEXT)

    assert screen.events == [(EVENT_WINDOW, WindowCommand(window=None), False)]
    assert _mode_of(display) is ScreenMode.MAXIMIZED
    assert output.summary == "기능 창 닫기"


# ── 듣기 ─────────────────────────────────────────────────


async def _answered(
    tool: Tool, arguments: dict[str, Any], agent: FakeAgentLink, result: BaseModel
) -> tuple[str, dict[str, Any], str]:
    """도구를 한 번 돌리고, 호스트 에이전트가 받은 명령과 인자, 도구가 낸 글을 돌려줍니다."""
    running = asyncio.create_task(tool.run(arguments, _CONTEXT))
    request = await agent.receive()
    await agent.send(
        KIND_CONTROL_RESULT,
        ControlResult(ok=True, data=result.model_dump(mode="json")),
        reply_to=request.id,
    )
    output = await running
    return request.payload["command"], request.payload["arguments"], output.text


async def test_muting_tells_the_model_how_to_unmute(
    control: HostControlService, agent: FakeAgentLink
) -> None:
    command, arguments, text = await _answered(
        SetListeningTool(host=control), {"listening": False}, agent, VoiceMuteData(is_muted=True)
    )

    assert (command, arguments) == (COMMAND_VOICE_SET_MUTED, {"is_muted": True})
    # 끈 뒤에는 말로 다시 켤 수 없으므로, 모델이 다시 켜는 길을 사용자에게 알리게 합니다(VO-08).
    assert "단축키" in text
    assert "트레이" in text


async def test_unmuting_from_the_chat_panel(
    control: HostControlService, agent: FakeAgentLink
) -> None:
    command, arguments, text = await _answered(
        SetListeningTool(host=control), {"listening": True}, agent, VoiceMuteData(is_muted=False)
    )

    assert (command, arguments) == (COMMAND_VOICE_SET_MUTED, {"is_muted": False})
    assert text == "듣기를 다시 켰습니다."


async def test_listening_cannot_change_without_the_agent(control: HostControlService) -> None:
    with pytest.raises(ToolError, match="듣기를 바꾸지 못했습니다"):
        await SetListeningTool(host=control).run({"listening": False}, _CONTEXT)
