"""
@file test_app_tools.py
@description 프로그램, 창 배치, 미디어 도구(SVC-BLT-02)의 등급, 요약, 호스트 에이전트에 보내는 명령과 결과의 글을 확인합니다(PC-01, 07, 08).
@module backend.tests.test_app_tools

테스트가 호스트 에이전트 노릇을 합니다. 실제 프로그램은 건드리지 않습니다.
"""

import asyncio
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from typing import Any

import pytest
from pydantic import BaseModel

from backend.app.services.host_connection_service import HostConnectionService
from backend.app.services.host_control_service import HostControlService
from backend.app.services.tool_grading import decide_grade
from backend.app.tools.app_tools import (
    REASON_FORCE,
    ArrangeWindowTool,
    CloseProgramTool,
    ControlMediaTool,
    ListProgramsTool,
    OpenProgramTool,
    SwitchToProgramTool,
)
from backend.app.tools.base import OperatedWindow, Tool, ToolContext, ToolError, ToolOutput
from backend.tests.voice_fakes import FakeAgentLink
from shared.domain.tools import ExecutionLocation, PermissionGrade, RequestChannel
from shared.protocol.host_control import (
    CAPABILITY_CONTROL,
    COMMAND_APPS_CLOSE,
    COMMAND_APPS_FOCUS,
    COMMAND_APPS_LAUNCH,
    COMMAND_APPS_LIST,
    COMMAND_APPS_RUNNING,
    COMMAND_MEDIA_CONTROL,
    COMMAND_WINDOWS_ARRANGE,
    KIND_CONTROL_RESULT,
    AppActionData,
    AppActionStatus,
    AppListData,
    AppRunningData,
    ControlErrorCode,
    ControlResult,
    MediaAction,
    MediaControlData,
    RunningApp,
    ScreenRect,
    WindowPlacement,
)

_CONTEXT = ToolContext(
    turn_id="t1",
    conversation_id=None,
    channel=RequestChannel.SCREEN,
    now=datetime(2026, 12, 1, 9, 0, tzinfo=UTC),
)


@pytest.fixture
def host() -> HostConnectionService:
    return HostConnectionService(heartbeat_seconds=30)


@pytest.fixture
def control(host: HostConnectionService) -> HostControlService:
    return HostControlService(host=host)


@pytest.fixture
async def agent(host: HostConnectionService) -> AsyncIterator[FakeAgentLink]:
    """명령을 받을 수 있다고 알린 시험용 호스트 에이전트."""
    link = FakeAgentLink()
    serving = asyncio.create_task(host.serve(link))
    await link.hello(capabilities=(CAPABILITY_CONTROL,))
    yield link
    link.disconnect()
    await serving


async def _answered(
    tool: Tool, arguments: dict[str, Any], agent: FakeAgentLink, result: BaseModel
) -> tuple[dict[str, Any], ToolOutput]:
    """도구를 한 번 돌리고, 호스트 에이전트가 받은 요청과 도구가 낸 결과를 돌려줍니다."""
    running = asyncio.create_task(tool.run(arguments, _CONTEXT))
    request = await agent.receive()
    await agent.send(
        KIND_CONTROL_RESULT,
        ControlResult(ok=True, data=result.model_dump(mode="json")),
        reply_to=request.id,
    )
    return request.payload, await running


# ── 등급과 요약 ───────────────────────────────────────────


def test_program_tools_are_light_and_only_the_list_runs_unattended(
    control: HostControlService,
) -> None:
    tools: list[Tool] = [
        ListProgramsTool(host=control),
        OpenProgramTool(host=control),
        SwitchToProgramTool(host=control),
        CloseProgramTool(host=control),
        ArrangeWindowTool(host=control),
        ControlMediaTool(host=control),
    ]

    described = [
        (tool.spec.name, tool.spec.base_grade, tool.spec.unattended_allowed) for tool in tools
    ]

    assert described == [
        ("list_programs", PermissionGrade.READ, True),
        ("open_program", PermissionGrade.LIGHT, False),
        ("switch_to_program", PermissionGrade.LIGHT, False),
        ("close_program", PermissionGrade.LIGHT, False),
        ("arrange_window", PermissionGrade.LIGHT, False),
        ("control_media", PermissionGrade.LIGHT, False),
    ]
    assert all(tool.spec.location is ExecutionLocation.HOST_AGENT for tool in tools)
    assert not any(tool.spec.reads_external for tool in tools)


def test_force_close_needs_approval(control: HostControlService) -> None:
    tool = CloseProgramTool(host=control)

    plain = decide_grade(tool, {"name": "크롬"}, after_external_content=False)
    not_forced = decide_grade(tool, {"name": "크롬", "force": False}, after_external_content=False)
    forced = decide_grade(tool, {"name": "크롬", "force": True}, after_external_content=False)

    assert plain.grade is PermissionGrade.LIGHT
    assert not_forced.grade is PermissionGrade.LIGHT
    assert (forced.grade, forced.reasons) == (PermissionGrade.REVERSIBLE, (REASON_FORCE,))


def test_program_actions_after_outside_content_need_approval(
    control: HostControlService,
) -> None:
    # 웹 페이지 같은 바깥의 글을 읽은 뒤에는 프로그램을 실행하거나 닫는 일도 승인을 받습니다(SEC-03).
    opened = decide_grade(
        OpenProgramTool(host=control), {"name": "크롬"}, after_external_content=True
    )
    listed = decide_grade(ListProgramsTool(host=control), {}, after_external_content=True)

    assert opened.grade is PermissionGrade.REVERSIBLE
    assert listed.grade is PermissionGrade.READ


async def test_summaries_name_the_program_and_warn_about_force(
    control: HostControlService,
) -> None:
    opened = await OpenProgramTool(host=control).summarize({"name": "크롬"})
    closed = await CloseProgramTool(host=control).summarize({"name": "워드"})
    forced = await CloseProgramTool(host=control).summarize({"name": "워드", "force": True})
    listed = await ListProgramsTool(host=control).summarize({"kind": "installed"})

    assert (opened.title, opened.target, opened.impact) == ("프로그램 실행", "크롬", None)
    assert (closed.title, closed.target, closed.impact) == ("프로그램 종료", "워드", None)
    assert (forced.title, forced.target) == ("프로그램 강제 종료", "워드")
    assert forced.impact == "저장하지 않은 작업을 잃을 수 있습니다."
    assert (listed.title, listed.target) == ("프로그램 목록", "설치됨")


# ── 목록 ─────────────────────────────────────────────────


async def test_running_programs_are_listed_front_first(
    control: HostControlService, agent: FakeAgentLink
) -> None:
    running = AppRunningData(
        apps=[
            RunningApp(
                name="chrome.exe", title="뉴스 - Chrome", window_count=2, is_foreground=True
            ),
            RunningApp(name="WINWORD.EXE", title="보고서.docx - Word", window_count=1),
        ]
    )

    request, output = await _answered(ListProgramsTool(host=control), {}, agent, running)

    assert (request["command"], request["arguments"]) == (COMMAND_APPS_RUNNING, {})
    assert output.text == (
        "[실행 중인 프로그램] (앞에 있는 것부터)\n"
        '1. chrome.exe: "뉴스 - Chrome", 창 2개 (지금 쓰는 창)\n'
        '2. WINWORD.EXE: "보고서.docx - Word"'
    )
    assert (output.summary, output.is_error) == ("2개", False)


async def test_installed_programs_are_listed_with_what_was_left_out(
    control: HostControlService, agent: FakeAgentLink
) -> None:
    listed = AppListData(names=["Visual Studio 2022", "Visual Studio Code"], total=5)
    arguments = {"kind": "installed", "query": "비주얼", "limit": 2}

    request, output = await _answered(ListProgramsTool(host=control), arguments, agent, listed)

    assert request["command"] == COMMAND_APPS_LIST
    assert request["arguments"] == {"query": "비주얼", "limit": 2}
    assert output.text == (
        "[설치된 프로그램]\n"
        "- Visual Studio 2022\n"
        "- Visual Studio Code\n"
        "모두 5개 가운데 2개만 보였습니다."
    )
    assert output.summary == "5개"


async def test_empty_lists_say_so(control: HostControlService, agent: FakeAgentLink) -> None:
    tool = ListProgramsTool(host=control)

    _, running = await _answered(tool, {}, agent, AppRunningData(apps=[]))
    request, installed = await _answered(
        tool, {"kind": "installed"}, agent, AppListData(names=[], total=0)
    )

    assert running.text == "창이 떠 있는 프로그램이 없습니다."
    assert installed.text == "맞는 설치된 프로그램이 없습니다."
    assert request["arguments"] == {"query": None, "limit": 50}


# ── 실행, 전환, 닫기 ──────────────────────────────────────


async def test_open_sends_the_spoken_name_and_reports_the_real_one(
    control: HostControlService, agent: FakeAgentLink
) -> None:
    done = AppActionData(status=AppActionStatus.DONE, name="Google Chrome")

    request, output = await _answered(OpenProgramTool(host=control), {"name": "크롬"}, agent, done)

    assert (request["command"], request["arguments"]) == (COMMAND_APPS_LAUNCH, {"name": "크롬"})
    assert (output.text, output.summary) == ("실행했습니다: Google Chrome", "Google Chrome")
    assert not output.is_error


async def test_open_asks_the_user_when_several_programs_fit(
    control: HostControlService, agent: FakeAgentLink
) -> None:
    several = AppActionData(
        status=AppActionStatus.AMBIGUOUS, candidates=["Visual Studio 2022", "Visual Studio Code"]
    )

    _, output = await _answered(
        OpenProgramTool(host=control), {"name": "비주얼 스튜디오"}, agent, several
    )

    assert output.is_error
    assert output.summary == "맞는 프로그램이 여럿"
    assert "Visual Studio 2022, Visual Studio Code" in output.text
    assert "하지 않았습니다" in output.text
    assert "사용자에게 물은 뒤" in output.text


async def test_open_and_switch_explain_what_was_not_found(
    control: HostControlService, agent: FakeAgentLink
) -> None:
    missing = AppActionData(status=AppActionStatus.NOT_FOUND)

    _, opened = await _answered(OpenProgramTool(host=control), {"name": "포토샵"}, agent, missing)
    request, switched = await _answered(
        SwitchToProgramTool(host=control), {"name": "포토샵"}, agent, missing
    )

    assert opened.is_error
    assert '설치된 프로그램에서 "포토샵"을 찾지 못했습니다' in opened.text
    assert request["command"] == COMMAND_APPS_FOCUS
    assert switched.is_error
    assert '실행 중인 프로그램에서 "포토샵"을 찾지 못했습니다' in switched.text


async def test_switch_brings_the_program_to_the_front(
    control: HostControlService, agent: FakeAgentLink
) -> None:
    done = AppActionData(status=AppActionStatus.DONE, name="WINWORD.EXE", window_count=1)

    _, output = await _answered(SwitchToProgramTool(host=control), {"name": "워드"}, agent, done)

    assert (output.text, output.is_error) == ("맨 앞으로 가져왔습니다: WINWORD.EXE", False)
    # 창의 자리를 모르면 화면에 표시할 것을 싣지 않습니다.
    assert output.operated is None


async def test_window_actions_tell_the_screen_which_window_was_worked_on(
    control: HostControlService, agent: FakeAgentLink
) -> None:
    rect = ScreenRect(left=960, top=0, width=960, height=1040)
    done = AppActionData(
        status=AppActionStatus.DONE,
        name="WINWORD.EXE",
        window_count=1,
        rect=rect,
        window_title="보고서.docx - Word",
    )
    untitled = done.model_copy(update={"window_title": None})

    _, switched = await _answered(SwitchToProgramTool(host=control), {"name": "워드"}, agent, done)
    _, placed = await _answered(
        ArrangeWindowTool(host=control), {"name": "워드", "placement": "right"}, agent, done
    )

    _, nameless = await _answered(
        SwitchToProgramTool(host=control), {"name": "워드"}, agent, untitled
    )

    # 화면이 그 창에 "프라이데이 조작 중" 표시를 그립니다(UI-16). 사람이 알아보는 창의 제목을 먼저 씁니다.
    assert switched.operated == OperatedWindow(name="보고서.docx - Word", rect=rect)
    assert placed.operated == OperatedWindow(name="보고서.docx - Word", rect=rect)
    # 제목이 없는 창은 프로그램의 이름으로 적습니다.
    assert nameless.operated == OperatedWindow(name="WINWORD.EXE", rect=rect)


async def test_close_reports_how_it_closed(
    control: HostControlService, agent: FakeAgentLink
) -> None:
    tool = CloseProgramTool(host=control)
    done = AppActionData(status=AppActionStatus.DONE, name="chrome.exe", window_count=2)

    plain_request, plain = await _answered(tool, {"name": "크롬"}, agent, done)
    forced_request, forced = await _answered(tool, {"name": "크롬", "force": True}, agent, done)

    assert plain_request["command"] == COMMAND_APPS_CLOSE
    assert plain_request["arguments"] == {"name": "크롬", "force": False}
    assert plain.text == "닫았습니다: chrome.exe (창 2개)"
    assert forced_request["arguments"] == {"name": "크롬", "force": True}
    assert forced.text == "강제로 끝냈습니다: chrome.exe (창 2개)"


async def test_close_tells_when_a_window_stays_and_does_not_force(
    control: HostControlService, agent: FakeAgentLink
) -> None:
    left = AppActionData(status=AppActionStatus.STILL_OPEN, name="WINWORD.EXE", window_count=1)

    _, output = await _answered(CloseProgramTool(host=control), {"name": "워드"}, agent, left)

    assert output.is_error
    assert output.summary == "창이 남아 있음"
    assert "창 1개가 남아 있습니다" in output.text
    assert "저장할지 묻는 중일 수 있습니다" in output.text
    assert "강제로 끝내지 않았습니다" in output.text


async def test_refusal_from_the_host_agent_is_passed_on(
    control: HostControlService, agent: FakeAgentLink
) -> None:
    tool = CloseProgramTool(host=control)
    running = asyncio.create_task(tool.run({"name": "탐색기", "force": True}, _CONTEXT))
    request = await agent.receive()
    refusal = ControlResult(
        ok=False,
        error_code=ControlErrorCode.FAILED,
        error_detail="시스템 프로세스와 프라이데이 자신은 강제로 끝내지 않습니다: explorer.exe",
    )

    await agent.send(KIND_CONTROL_RESULT, refusal, reply_to=request.id)

    with pytest.raises(ToolError, match=r"프로그램을 닫지 못했습니다\. 시스템 프로세스와"):
        await running


# ── 창 배치 ───────────────────────────────────────────────


async def test_arrange_summaries_say_which_window_and_how(control: HostControlService) -> None:
    tool = ArrangeWindowTool(host=control)

    named = await tool.summarize({"name": "크롬", "placement": "left"})
    front = await tool.summarize({"placement": "maximize"})
    everything = await tool.summarize({"name": "크롬", "placement": "minimize_all"})

    assert (named.title, named.target) == ("창 배치", "크롬 · 왼쪽 절반")
    assert front.target == "지금 쓰는 창 · 최대화"
    assert everything.target == "모든 창 · 모두 내리기"


async def test_arrange_sends_the_placement_and_says_what_was_done(
    control: HostControlService, agent: FakeAgentLink
) -> None:
    tool = ArrangeWindowTool(host=control)
    done = AppActionData(
        status=AppActionStatus.DONE,
        name="chrome.exe",
        window_count=1,
        rect=ScreenRect(left=0, top=0, width=960, height=1040),
    )

    named_request, named = await _answered(tool, {"name": "크롬", "placement": "left"}, agent, done)
    front_request, front = await _answered(tool, {"placement": "next_monitor"}, agent, done)

    assert named_request["command"] == COMMAND_WINDOWS_ARRANGE
    assert named_request["arguments"] == {"name": "크롬", "placement": "left"}
    assert (named.text, named.summary) == (
        "화면의 왼쪽 절반에 놓았습니다: chrome.exe",
        "chrome.exe",
    )
    assert front_request["arguments"] == {"name": None, "placement": "next_monitor"}
    assert front.text == "다음 모니터로 옮겼습니다: chrome.exe"


@pytest.mark.parametrize("placement", list(WindowPlacement))
async def test_every_placement_has_its_words(
    control: HostControlService, agent: FakeAgentLink, placement: WindowPlacement
) -> None:
    # 배치를 더하면 승인 판에 적는 말과 결과를 알리는 말도 함께 더해야 합니다.
    tool = ArrangeWindowTool(host=control)
    done = AppActionData(status=AppActionStatus.DONE, name="chrome.exe", window_count=1)

    summary = await tool.summarize({"name": "크롬", "placement": placement.value})
    _, output = await _answered(tool, {"name": "크롬", "placement": placement.value}, agent, done)

    assert summary.target is not None
    assert " · " in summary.target
    assert output.text.endswith(("chrome.exe", "개)."))
    assert not output.is_error


async def test_minimize_all_ignores_a_name_and_counts_the_windows(
    control: HostControlService, agent: FakeAgentLink
) -> None:
    done = AppActionData(status=AppActionStatus.DONE, window_count=6)

    request, output = await _answered(
        ArrangeWindowTool(host=control),
        {"name": "크롬", "placement": "minimize_all"},
        agent,
        done,
    )

    assert request["arguments"] == {"name": None, "placement": "minimize_all"}
    assert (output.text, output.summary) == ("모든 창을 내렸습니다(창 6개).", "창 6개")


async def test_arrange_explains_what_it_could_not_find(
    control: HostControlService, agent: FakeAgentLink
) -> None:
    tool = ArrangeWindowTool(host=control)
    missing = AppActionData(status=AppActionStatus.NOT_FOUND)
    several = AppActionData(status=AppActionStatus.AMBIGUOUS, candidates=["Code.exe", "devenv.exe"])

    _, no_front = await _answered(tool, {"placement": "maximize"}, agent, missing)
    _, not_running = await _answered(
        tool, {"name": "스팀", "placement": "maximize"}, agent, missing
    )
    _, ambiguous = await _answered(
        tool, {"name": "비주얼 스튜디오", "placement": "left"}, agent, several
    )

    assert no_front.is_error
    assert no_front.text.startswith("지금 쓰는 창을 찾지 못했습니다.")
    assert not_running.is_error
    assert '실행 중인 프로그램에서 "스팀"을 찾지 못했습니다' in not_running.text
    assert ambiguous.is_error
    assert "Code.exe, devenv.exe" in ambiguous.text


# ── 미디어 ────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("action", "label"),
    [
        (MediaAction.PLAY_PAUSE, "재생/일시정지"),
        (MediaAction.NEXT, "다음"),
        (MediaAction.PREVIOUS, "이전"),
        (MediaAction.STOP, "정지"),
    ],
)
async def test_media_key_is_pressed_without_claiming_what_happened(
    control: HostControlService, agent: FakeAgentLink, action: MediaAction, label: str
) -> None:
    tool = ControlMediaTool(host=control)

    summary = await tool.summarize({"action": action.value})
    request, output = await _answered(
        tool, {"action": action.value}, agent, MediaControlData(action=action)
    )

    assert (summary.title, summary.target) == ("미디어 제어", label)
    assert (request["command"], request["arguments"]) == (
        COMMAND_MEDIA_CONTROL,
        {"action": action.value},
    )
    assert output.text == (
        f"{label} 키를 눌렀습니다. 재생 중인 것이 있었는지, 실제로 바뀌었는지는 알 수 없습니다."
    )
    assert (output.summary, output.is_error) == (label, False)
