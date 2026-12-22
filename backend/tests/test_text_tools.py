"""
@file test_text_tools.py
@description 받아 적기와 클립보드 도구(SVC-BLT-02)의 등급, 요약, 호스트 에이전트에 보내는 명령과 결과의 글을 확인합니다(PC-09).
@module backend.tests.test_text_tools

테스트가 호스트 에이전트 노릇을 합니다. 실제 키보드 입력이나 클립보드는 건드리지 않습니다.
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
from backend.app.tools.base import OperatedWindow, Tool, ToolContext, ToolError, ToolOutput
from backend.app.tools.text_tools import ReadClipboardTool, TypeTextTool, WriteClipboardTool
from backend.tests.voice_fakes import FakeAgentLink
from shared.domain.tools import ExecutionLocation, PermissionGrade, RequestChannel, ToolGroup
from shared.protocol.host_control import (
    CAPABILITY_CONTROL,
    COMMAND_CLIPBOARD_READ,
    COMMAND_CLIPBOARD_WRITE,
    COMMAND_TEXT_TYPE,
    KIND_CONTROL_RESULT,
    ClipboardReadData,
    ClipboardWriteData,
    ControlErrorCode,
    ControlResult,
    ScreenRect,
    TextTypeData,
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


def test_typing_and_copying_are_light_and_reading_is_free(control: HostControlService) -> None:
    tools: list[Tool] = [
        TypeTextTool(host=control),
        ReadClipboardTool(host=control),
        WriteClipboardTool(host=control),
    ]

    described = [(tool.spec.name, tool.spec.base_grade, tool.spec.group) for tool in tools]

    assert described == [
        ("type_text", PermissionGrade.LIGHT, ToolGroup.APPS),
        ("read_clipboard", PermissionGrade.READ, ToolGroup.LOOKUP),
        ("write_clipboard", PermissionGrade.LIGHT, ToolGroup.APPS),
    ]
    assert all(tool.spec.location is ExecutionLocation.HOST_AGENT for tool in tools)
    assert not any(tool.spec.unattended_allowed for tool in tools)


def test_clipboard_text_counts_as_outside_content(control: HostControlService) -> None:
    # 복사해 둔 글은 웹에서 온 것일 수 있어, 읽은 뒤의 동작은 승인을 받게 됩니다(SEC-03).
    assert ReadClipboardTool(host=control).spec.reads_external
    assert not TypeTextTool(host=control).spec.reads_external


def test_typing_after_outside_content_needs_approval(control: HostControlService) -> None:
    tool = TypeTextTool(host=control)

    plain = decide_grade(tool, {"text": "안녕하세요"}, after_external_content=False)
    after = decide_grade(tool, {"text": "안녕하세요"}, after_external_content=True)

    assert plain.grade is PermissionGrade.LIGHT
    assert after.grade is PermissionGrade.REVERSIBLE


@pytest.mark.parametrize(
    ("request_text", "succeeded", "is_early"),
    [
        ("메모장 열고 가나다라고 써", frozenset(), True),
        ("계산기 켜고 메모장도 켜서 안녕이라고 써줘", frozenset({"web_search"}), True),
        ("메모장 열고 가나다라고 써", frozenset({"open_program"}), False),
        ("메모장으로 가서 열어서 써", frozenset({"switch_to_program"}), False),
        ("하이라고 적어 줘", frozenset(), False),
    ],
)
def test_typing_before_opening_the_program_asked_for_is_sent_back(
    control: HostControlService, request_text: str, succeeded: frozenset[str], is_early: bool
) -> None:
    tool = TypeTextTool(host=control)

    # "열고 써"인데 아직 열지 않았으면, 맨 앞의 다른 창에 적히지 않게 실행하지 않고 돌려보냅니다.
    reason = tool.out_of_order({"text": "가나다"}, request_text, succeeded)
    assert (reason is not None) is is_early


@pytest.mark.parametrize(
    ("request_text", "text", "fitted"),
    [
        ("한 줄 더 반가워라고 써줘", "반가워", "\n반가워"),
        ("한 줄 더 반가워라고 써줘", "\n반가워", "\n반가워"),
        # 줄바꿈 대신 글자 그대로 적은 백슬래시와 n은 줄바꿈으로 바꿉니다.
        ("한 줄 더 반가워라고 써줘", "\\n반가워", "\n반가워"),
        ("할 일이라고 쓰고 다음 줄에 청소, 그 다음 줄에 빨래라고 써줘", "할 일", "할 일"),
        ("할 일이라고 쓰고 다음 줄에 청소, 그 다음 줄에 빨래라고 써줘", "청소", "\n청소"),
        ("할 일이라고 쓰고 다음 줄에 청소라고 써줘", "할 일\n청소", "할 일\n청소"),
        ("장보기라고 쓰고 그 아래 줄에 계란, 우유라고 써줘", "계란, 우유", "\n계란, 우유"),
        # 새 줄에 적으라는 말이 없으면 건드리지 않습니다.
        ("메모장에 가나다라고 써", "가나다", "가나다"),
        ("메모장에 a\\nb라고 써", "a\\nb", "a\\nb"),
    ],
)
def test_text_asked_for_on_a_new_line_gets_its_line_break(
    control: HostControlService, request_text: str, text: str, fitted: str
) -> None:
    tool = TypeTextTool(host=control)

    # 새 줄에 적으라는 글을 줄바꿈 없이 적으면 앞 글에 붙으므로 줄바꿈을 채웁니다.
    assert tool.fit_to_request({"text": text}, request_text)["text"] == fitted


@pytest.mark.parametrize(
    ("request_text", "arguments", "program", "is_guess"),
    [
        # 모델이 program을 비우면 사용자의 말에서 짐작해 채우고, 짐작이라고 표시합니다.
        ("메모장에 가나다라고 써", {"text": "가나다"}, "메모장", True),
        ("워드에다가 보고서 초안이라고 적어 줘", {"text": "보고서 초안"}, "워드", True),
        # 모델이 적은 program은 그대로 둡니다.
        ("메모장에 가나다라고 써", {"text": "가나다", "program": "메모장"}, "메모장", None),
        # 자리를 가리키는 말은 프로그램이 아닙니다.
        ("여기에 가나다라고 써", {"text": "가나다"}, None, None),
        ("가나다라고 받아 적어 줘", {"text": "가나다"}, None, None),
    ],
)
def test_the_program_named_in_the_request_is_filled_in_as_a_guess(
    control: HostControlService,
    request_text: str,
    arguments: dict[str, object],
    program: str | None,
    is_guess: bool | None,
) -> None:
    fitted = TypeTextTool(host=control).fit_to_request(arguments, request_text)

    assert fitted.get("program") == program
    assert fitted.get("program_is_guess") == is_guess


@pytest.mark.parametrize(
    ("text", "target"),
    [
        ("내일 회의는 3시", "내일 회의는 3시"),
        ("첫 줄\n둘째 줄", "첫 줄 둘째 줄"),
        ("가" * 60, "가" * 39 + "…"),
    ],
)
async def test_summaries_show_the_start_of_the_text(
    control: HostControlService, text: str, target: str
) -> None:
    typed = await TypeTextTool(host=control).summarize({"text": text})
    copied = await WriteClipboardTool(host=control).summarize({"text": text})

    assert (typed.title, typed.target) == ("받아 적기", target)
    assert (copied.title, copied.target) == ("클립보드에 넣기", target)


# ── 받아 적기 ─────────────────────────────────────────────


async def test_typing_sends_the_text_as_spoken_and_names_the_window(
    control: HostControlService, agent: FakeAgentLink
) -> None:
    result = TextTypeData(
        typed_characters=9, app_name="Notepad.exe", window_title="제목 없음 - 메모장"
    )

    request, output = await _answered(
        TypeTextTool(host=control), {"text": "내일 회의는 3시"}, agent, result
    )

    assert request["command"] == COMMAND_TEXT_TYPE
    assert request["arguments"] == {
        "text": "내일 회의는 3시",
        "app_name": None,
        "app_name_guessed": False,
    }
    assert output.text == (
        '"제목 없음 - 메모장" 창에 9자를 적었습니다. 어느 창에 적었는지 사용자에게 그대로 알려 주세요. '
        "보내기나 확인 키(Enter)는 누르지 않았습니다."
    )
    # 활동 기록에도 글을 받은 프로그램이 남습니다.
    assert output.summary == "Notepad.exe · 9자"
    assert output.operated is None


@pytest.mark.parametrize(
    ("arguments", "app_name", "is_guessed"),
    [
        ({"text": "메모", "program": "메모장"}, "메모장", False),
        ({"text": "메모", "program": "메모장", "program_is_guess": True}, "메모장", True),
    ],
)
async def test_typing_passes_the_program_to_type_into(
    control: HostControlService,
    agent: FakeAgentLink,
    arguments: dict[str, object],
    app_name: str,
    is_guessed: bool,
) -> None:
    result = TextTypeData(typed_characters=2, app_name="Notepad.exe")

    request, _ = await _answered(TypeTextTool(host=control), arguments, agent, result)

    assert request["arguments"] == {
        "text": "메모",
        "app_name": app_name,
        "app_name_guessed": is_guessed,
    }


async def test_typing_tells_the_screen_which_window_took_the_text(
    control: HostControlService, agent: FakeAgentLink
) -> None:
    rect = ScreenRect(left=100, top=100, width=800, height=600)
    result = TextTypeData(
        typed_characters=2, app_name="Notepad.exe", window_title="제목 없음 - 메모장", rect=rect
    )

    _, output = await _answered(TypeTextTool(host=control), {"text": "메모"}, agent, result)

    assert output.operated == OperatedWindow(name="제목 없음 - 메모장", rect=rect)


@pytest.mark.parametrize(
    ("result", "start"),
    [
        (
            TextTypeData(typed_characters=8, line_breaks=1, app_name="Notepad.exe"),
            "Notepad.exe 창에 8자(줄바꿈 1번)를 적었습니다.",
        ),
        (TextTypeData(typed_characters=2), "지금 쓰는 창에 2자를 적었습니다."),
    ],
)
async def test_typing_reports_line_breaks_and_unknown_windows(
    control: HostControlService, agent: FakeAgentLink, result: TextTypeData, start: str
) -> None:
    _, output = await _answered(TypeTextTool(host=control), {"text": "우유\n달걀"}, agent, result)

    assert output.text.startswith(start)


@pytest.mark.parametrize("arguments", [{}, {"text": ""}, {"text": "   "}, {"text": "가" * 2001}])
async def test_empty_or_too_long_text_is_refused_before_asking(
    control: HostControlService, agent: FakeAgentLink, arguments: dict[str, Any]
) -> None:
    with pytest.raises(ToolError, match=r"text에 적을 글을 넣어야 합니다|글이 너무 깁니다"):
        await TypeTextTool(host=control).run(arguments, _CONTEXT)

    assert agent.pending_kinds() == []


async def test_refusal_from_the_host_agent_is_passed_on(
    control: HostControlService, agent: FakeAgentLink
) -> None:
    running = asyncio.create_task(
        TypeTextTool(host=control).run({"text": "del /q *.*\n"}, _CONTEXT)
    )
    request = await agent.receive()
    refusal = ControlResult(
        ok=False,
        error_code=ControlErrorCode.FAILED,
        error_detail="터미널 창(cmd.exe)에는 줄바꿈이 든 글을 적지 않습니다.",
    )
    await agent.send(KIND_CONTROL_RESULT, refusal, reply_to=request.id)

    with pytest.raises(ToolError, match=r"글을 적지 못했습니다\. 터미널 창\(cmd\.exe\)에는"):
        await running


# ── 클립보드 ──────────────────────────────────────────────


async def test_clipboard_text_is_returned_marked_as_clipboard(
    control: HostControlService, agent: FakeAgentLink
) -> None:
    result = ClipboardReadData(text="복사해 둔 글", total_characters=7)

    request, output = await _answered(ReadClipboardTool(host=control), {}, agent, result)

    assert request["command"] == COMMAND_CLIPBOARD_READ
    assert request["arguments"] == {"max_characters": 4000}
    assert output.text == "[클립보드의 글]\n복사해 둔 글"
    assert output.summary == "7자"


async def test_cut_clipboard_text_says_how_much_was_read(
    control: HostControlService, agent: FakeAgentLink
) -> None:
    result = ClipboardReadData(text="가" * 20, total_characters=50, is_cut=True)

    request, output = await _answered(
        ReadClipboardTool(host=control), {"max_characters": 20}, agent, result
    )

    assert request["arguments"] == {"max_characters": 20}
    assert output.text.endswith("[전체 50자 가운데 앞의 20자만 읽었습니다.]")


async def test_clipboard_without_text_is_said_plainly(
    control: HostControlService, agent: FakeAgentLink
) -> None:
    _, output = await _answered(ReadClipboardTool(host=control), {}, agent, ClipboardReadData())

    assert output.text == "클립보드에 글이 없습니다(비어 있거나, 그림이나 파일이 들어 있습니다)."
    assert output.summary == "글 없음"


async def test_copying_says_the_old_content_is_gone_and_nothing_was_pasted(
    control: HostControlService, agent: FakeAgentLink
) -> None:
    request, output = await _answered(
        WriteClipboardTool(host=control),
        {"text": "이름\t나이"},
        agent,
        ClipboardWriteData(characters=5),
    )

    assert request["command"] == COMMAND_CLIPBOARD_WRITE
    assert request["arguments"] == {"text": "이름\t나이"}
    assert output.text == (
        "클립보드에 5자를 넣었습니다. 전에 있던 내용은 지워졌습니다. 붙여 넣기는 하지 않았습니다."
    )
