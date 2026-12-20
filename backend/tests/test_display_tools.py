"""
@file test_display_tools.py
@description 프라이데이의 화면과 듣기를 다루는 도구(SVC-BLT)의 등급, 요약, 화면에 알리는 내용, 호스트 에이전트에 보내는 명령을 확인합니다(UI-13, UI-17, VO-08).
@module backend.tests.test_display_tools

테스트가 호스트 에이전트 노릇을 합니다.
"""

import asyncio
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from pydantic import BaseModel

from backend.app.schemas.display_options import (
    DisplayOptionsAvailability,
    DisplayOptionsBody,
    DisplayOptionsView,
)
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
from backend.app.tools.display_tools import (
    MoveFridayScreenTool,
    QuitFridayTool,
    SetListeningTool,
    SetScreenModeTool,
    ShowWindowTool,
)
from backend.tests.voice_fakes import FakeAgentLink
from shared.config.paths import RUNTIME_DIR_VARIABLE
from shared.domain.display import FeatureWindow, MarkMonitor, ScreenMode
from shared.domain.tools import ExecutionLocation, PermissionGrade, RequestChannel, ToolGroup
from shared.protocol.host_audio import COMMAND_VOICE_SET_MUTED, VoiceMuteData
from shared.protocol.host_control import (
    CAPABILITY_CONTROL,
    KIND_CONTROL_RESULT,
    ControlResult,
)
from shared.protocol.host_link import CAPABILITY_DISPLAY, KIND_DISPLAY_SET_MODE
from shared.protocol.host_quit import COMMAND_FRIDAY_QUIT, FridayQuitData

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


# ── 프라이데이 종료 ───────────────────────────────────────


async def test_quitting_friday_asks_first_and_says_the_pc_stays_on(
    control: HostControlService,
) -> None:
    tool = QuitFridayTool(host=control)

    summary = await tool.summarize({})

    # 말로 다시 켤 수 없으므로 승인을 받습니다. 사람이 앞에 있을 때의 일입니다.
    assert tool.spec.base_grade is PermissionGrade.REVERSIBLE
    assert tool.spec.location is ExecutionLocation.HOST_AGENT
    assert not tool.spec.unattended_allowed
    assert summary.title == "프라이데이 종료"
    assert summary.impact is not None and "PC는 그대로" in summary.impact


async def test_quitting_friday_sends_the_quit_and_tells_how_to_start_again(
    control: HostControlService, agent: FakeAgentLink, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv(RUNTIME_DIR_VARIABLE, raising=False)

    command, arguments, text = await _answered(
        QuitFridayTool(host=control), {}, agent, FridayQuitData(delay_seconds=8)
    )

    assert (command, arguments) == (COMMAND_FRIDAY_QUIT, {})
    assert text.startswith("8초 뒤에 프라이데이를 끕니다. PC는 끄지 않습니다.")
    assert "작업 스케줄러의 FRIDAY 작업" in text


async def test_quitting_an_installed_friday_points_to_the_start_menu(
    control: HostControlService,
    agent: FakeAgentLink,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    # 설치 파일로 설치한 프라이데이에는 작업 스케줄러의 작업이 없을 수 있어, 시작 메뉴로 다시 켜라고 알립니다.
    monkeypatch.setenv(RUNTIME_DIR_VARIABLE, str(tmp_path))

    _command, _arguments, text = await _answered(
        QuitFridayTool(host=control), {}, agent, FridayQuitData(delay_seconds=8)
    )

    assert "시작 메뉴의 FRIDAY" in text
    assert "작업 스케줄러" not in text


async def test_quitting_friday_fails_without_the_agent(control: HostControlService) -> None:
    with pytest.raises(ToolError, match="프라이데이를 끄지 못했습니다"):
        await QuitFridayTool(host=control).run({}, _CONTEXT)


def test_quit_description_rules_out_pc_power_and_restart(control: HostControlService) -> None:
    # "프라이데이 종료"가 PC 전원 끄기로 가서 PC가 꺼진 적이 있습니다.
    tool = QuitFridayTool(host=control)

    assert "control_power" in tool.spec.description
    assert "재시작" in tool.spec.description


@pytest.mark.parametrize(
    ("request_text", "is_refused"),
    [
        ("프라이데이 재시작", True),
        ("프라이데이 다시 시작해 줘", True),
        ("프라이데이 종료", False),
        ("프라이데이 꺼 줘", False),
    ],
)
def test_restart_request_does_not_just_quit(
    control: HostControlService, request_text: str, is_refused: bool
) -> None:
    # 다시 시작하는 기능은 없으므로, "재시작"에 끄기만 하고 말지 않습니다.
    reason = QuitFridayTool(host=control).mismatch({}, request_text)

    assert (reason is not None) == is_refused


# ── 프라이데이 화면 옮기기 ─────────────────────────────────────


class _Options:
    """표시 창의 설정을 흉내 내는 가짜. 바꾸라고 받은 것을 적어 둡니다."""

    def __init__(
        self,
        mark_monitor: MarkMonitor = MarkMonitor.PRIMARY,
        availability: DisplayOptionsAvailability = DisplayOptionsAvailability.READY,
    ) -> None:
        self.mark_monitor = mark_monitor
        self.availability = availability
        self.changes: list[DisplayOptionsBody] = []

    def _view(self) -> DisplayOptionsView:
        if self.availability is not DisplayOptionsAvailability.READY:
            return DisplayOptionsView(availability=self.availability)
        return DisplayOptionsView(
            availability=self.availability,
            over_fullscreen=False,
            capture_included=False,
            mark_monitor=self.mark_monitor,
        )

    async def read(self) -> DisplayOptionsView:
        return self._view()

    async def update(self, body: DisplayOptionsBody) -> DisplayOptionsView:
        self.changes.append(body)
        if body.mark_monitor is not None and self.availability is DisplayOptionsAvailability.READY:
            self.mark_monitor = body.mark_monitor
        return self._view()


async def test_friday_screen_moves_to_the_chosen_monitor() -> None:
    options = _Options()
    tool = MoveFridayScreenTool(options=options)

    summary = await tool.summarize({"monitor": "second"})
    output = await tool.run({"monitor": "second"}, _CONTEXT)

    assert (summary.title, summary.target) == ("프라이데이 화면 옮기기", "2번 모니터")
    assert options.changes == [DisplayOptionsBody(mark_monitor=MarkMonitor.SECOND)]
    assert output.text.startswith("프라이데이 화면과 마크를 2번 모니터에 띄웁니다.")
    assert tool.spec.base_grade is PermissionGrade.LIGHT


async def test_other_monitor_is_the_one_not_in_use() -> None:
    options = _Options(mark_monitor=MarkMonitor.SECOND)

    output = await MoveFridayScreenTool(options=options).run({"monitor": "other"}, _CONTEXT)

    assert options.mark_monitor is MarkMonitor.PRIMARY
    assert output.summary == "주 모니터(1번)"


async def test_friday_screen_cannot_move_without_the_host_agent() -> None:
    options = _Options(availability=DisplayOptionsAvailability.HOST_OFFLINE)

    with pytest.raises(ToolError, match="호스트 에이전트가 붙어 있지 않습니다"):
        await MoveFridayScreenTool(options=options).run({"monitor": "other"}, _CONTEXT)

    assert options.changes == []
