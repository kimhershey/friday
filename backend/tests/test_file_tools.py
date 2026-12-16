"""
@file test_file_tools.py
@description 파일 도구(SVC-BLT-03)의 등급 규칙, 승인을 물을 때의 요약, 호스트 에이전트에 보내는 명령과 결과의 글을 확인합니다(PC-02).
@module backend.tests.test_file_tools

테스트가 호스트 에이전트 노릇을 합니다. 실제 파일은 건드리지 않습니다.
"""

import asyncio
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from typing import Any

import pytest
from pydantic import BaseModel

from backend.app.services.file_operation_rules import (
    REASON_PERMANENT,
    REASON_PROTECTED,
    REASON_RUNS_PROGRAM,
    REASON_STARTUP,
    is_runnable,
    is_startup_place,
)
from backend.app.services.host_connection_service import HostConnectionService
from backend.app.services.host_control_service import HostControlService
from backend.app.services.tool_grading import EXTERNAL_CONTENT_REASON, decide_grade
from backend.app.tools.base import Tool, ToolContext, ToolError, ToolOutput
from backend.app.tools.file_tools import (
    CopyPathTool,
    CreateFolderTool,
    CreateTextFileTool,
    DeletePathTool,
    FindFilesTool,
    MovePathTool,
    OpenPathTool,
)
from backend.tests.voice_fakes import FakeAgentLink
from shared.domain.tools import (
    ExecutionLocation,
    PermissionGrade,
    RequestChannel,
    ToolCapability,
)
from shared.protocol.host_control import (
    CAPABILITY_CONTROL,
    COMMAND_FILES_COPY,
    COMMAND_FILES_CREATE,
    COMMAND_FILES_DELETE,
    COMMAND_FILES_INSPECT,
    COMMAND_FILES_MOVE,
    COMMAND_FILES_OPEN,
    COMMAND_FILES_SEARCH,
    KIND_CONTROL_RESULT,
    ControlErrorCode,
    ControlResult,
    FileChangeData,
    FileEntry,
    FileInspectData,
    FileSearchData,
)

_CONTEXT = ToolContext(
    turn_id="t1",
    conversation_id=None,
    channel=RequestChannel.SCREEN,
    now=datetime(2026, 12, 1, 7, 30, tzinfo=UTC),
)
_REPORT = "C:\\Users\\me\\Documents\\보고서.docx"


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


async def _answer(agent: FakeAgentLink, data: BaseModel) -> dict[str, Any]:
    """호스트 에이전트로서 명령 하나를 받아 결과로 답하고, 받은 요청의 내용을 돌려줍니다."""
    request = await agent.receive()
    result = ControlResult(ok=True, data=data.model_dump(mode="json"))
    await agent.send(KIND_CONTROL_RESULT, result, reply_to=request.id)
    return request.payload


async def _run(
    tool: Tool, arguments: dict[str, Any], agent: FakeAgentLink, data: BaseModel
) -> tuple[ToolOutput, dict[str, Any]]:
    """도구를 돌리고, 호스트 에이전트가 받은 요청과 도구의 결과를 돌려줍니다."""
    running = asyncio.create_task(tool.run(arguments, _CONTEXT))
    request = await _answer(agent, data)
    return await running, request


# ── 등급 규칙 ─────────────────────────────────────────────


@pytest.mark.parametrize(
    "path",
    ["C:\\Tools\\setup.EXE", "~/Downloads/install.msi", "~/run.ps1", "~/바로 가기.lnk", "~/a.sh "],
)
def test_programs_and_scripts_are_runnable(path: str) -> None:
    assert is_runnable(path)


@pytest.mark.parametrize(
    "path", ["~/보고서.docx", "~/사진.png", "~/exe", "~/Documents", "~/a.exe.txt"]
)
def test_documents_and_folders_are_not_runnable(path: str) -> None:
    assert not is_runnable(path)


@pytest.mark.parametrize(
    "path",
    [
        "~\\AppData\\Roaming\\Microsoft\\Windows\\Start Menu\\Programs\\Startup\\run.bat",
        "C:\\Users\\me\\AppData\\Roaming\\Microsoft\\Windows\\Start Menu\\Programs\\Startup",
        "~/.config/autostart/friday.desktop",
        "~/Library/LaunchAgents/a.plist",
    ],
)
def test_startup_places_are_recognised(path: str) -> None:
    assert is_startup_place(path)


@pytest.mark.parametrize(
    "path", ["~/Documents/Startup/a.txt", "~/Start Menu/Programs/Startup notes.txt", "~/a.txt"]
)
def test_other_places_are_not_startup_places(path: str) -> None:
    assert not is_startup_place(path)


def test_tools_run_on_the_host_agent_with_the_grades_of_the_table(
    control: HostControlService,
) -> None:
    tools: list[tuple[Tool, PermissionGrade, bool]] = [
        (FindFilesTool(host=control, timezone="Asia/Seoul"), PermissionGrade.READ, True),
        (OpenPathTool(host=control), PermissionGrade.LIGHT, False),
        (CreateFolderTool(host=control), PermissionGrade.LIGHT, False),
        (CreateTextFileTool(host=control), PermissionGrade.LIGHT, False),
        (MovePathTool(host=control), PermissionGrade.LIGHT, False),
        (CopyPathTool(host=control), PermissionGrade.LIGHT, False),
        (DeletePathTool(host=control), PermissionGrade.REVERSIBLE, False),
    ]

    for tool, grade, unattended in tools:
        assert tool.spec.base_grade is grade, tool.spec.name
        assert tool.spec.location is ExecutionLocation.HOST_AGENT
        assert tool.spec.unattended_allowed is unattended, tool.spec.name
    names = [tool.spec.name for tool, _grade, _unattended in tools]
    assert names == [
        "find_files",
        "open_path",
        "create_folder",
        "create_text_file",
        "move_path",
        "copy_path",
        "delete_path",
    ]
    writers = [tool.spec.name for tool, _g, _u in tools if tool.spec.capabilities]
    assert writers == ["create_folder", "create_text_file", "move_path", "copy_path", "delete_path"]
    assert all(
        tool.spec.capabilities == {ToolCapability.FILE_WRITE}
        for tool, _g, _u in tools
        if tool.spec.capabilities
    )


def test_ordinary_file_work_is_a_light_change(control: HostControlService) -> None:
    calls: list[tuple[Tool, dict[str, Any]]] = [
        (OpenPathTool(host=control), {"path": "~/Documents/보고서.docx"}),
        (CreateFolderTool(host=control), {"path": "~/Documents/여행"}),
        (CreateTextFileTool(host=control), {"path": "~/Desktop/메모.txt", "text": "우유"}),
        (MovePathTool(host=control), {"source": "~/a.txt", "destination": "D:\\백업\\a.txt"}),
        (CopyPathTool(host=control), {"source": "~/a.txt", "destination": "~/b.txt"}),
    ]

    for tool, arguments in calls:
        decision = decide_grade(tool, arguments, after_external_content=False)
        assert decision.grade is PermissionGrade.LIGHT, tool.spec.name

        # 웹 페이지 같은 외부 내용을 읽은 뒤에는 가벼운 변경도 확인을 받습니다.
        after_reading = decide_grade(tool, arguments, after_external_content=True)
        assert after_reading.grade is PermissionGrade.REVERSIBLE, tool.spec.name
        assert after_reading.reasons == (EXTERNAL_CONTENT_REASON,)


def test_opening_a_program_needs_approval(control: HostControlService) -> None:
    decision = decide_grade(
        OpenPathTool(host=control), {"path": "~/Downloads/setup.exe"}, after_external_content=False
    )

    assert decision.grade is PermissionGrade.REVERSIBLE
    assert decision.reasons == (REASON_RUNS_PROGRAM,)


def test_putting_things_where_they_start_by_themselves_needs_approval(
    control: HostControlService,
) -> None:
    startup = "~\\AppData\\Roaming\\Microsoft\\Windows\\Start Menu\\Programs\\Startup\\a.bat"
    calls: list[tuple[Tool, dict[str, Any]]] = [
        (CreateTextFileTool(host=control), {"path": startup, "text": "echo"}),
        (MovePathTool(host=control), {"source": "~/a.bat", "destination": startup}),
        (CopyPathTool(host=control), {"source": "~/a.bat", "destination": startup}),
    ]

    for tool, arguments in calls:
        decision = decide_grade(tool, arguments, after_external_content=False)
        assert decision.grade is PermissionGrade.REVERSIBLE, tool.spec.name
        assert decision.reasons == (REASON_STARTUP,)


def test_changing_system_folders_is_forbidden(control: HostControlService) -> None:
    hosts = "C:\\Windows\\System32\\drivers\\etc\\hosts"
    calls: list[tuple[Tool, dict[str, Any]]] = [
        (CreateFolderTool(host=control), {"path": "C:\\Windows\\새 폴더"}),
        (CreateTextFileTool(host=control), {"path": "C:\\Program Files\\a.txt", "text": ""}),
        (MovePathTool(host=control), {"source": hosts, "destination": "~/hosts"}),
        (MovePathTool(host=control), {"source": "~/hosts", "destination": hosts}),
        (CopyPathTool(host=control), {"source": "~/hosts", "destination": hosts}),
        (DeletePathTool(host=control), {"path": "C:\\Windows"}),
        (DeletePathTool(host=control), {"path": "C:\\Users\\me", "permanent": True}),
        (DeletePathTool(host=control), {"path": "~"}),
    ]

    for tool, arguments in calls:
        decision = decide_grade(tool, arguments, after_external_content=False)
        assert decision.grade is PermissionGrade.FORBIDDEN, (tool.spec.name, arguments)
        assert decision.reasons == (REASON_PROTECTED,)


def test_copying_out_of_a_system_folder_is_only_reading_it(control: HostControlService) -> None:
    arguments = {"source": "C:\\Windows\\Fonts\\malgun.ttf", "destination": "~/Desktop/malgun.ttf"}

    decision = decide_grade(CopyPathTool(host=control), arguments, after_external_content=False)

    assert decision.grade is PermissionGrade.LIGHT


def test_deleting_goes_to_the_trash_with_approval_and_permanently_is_irreversible(
    control: HostControlService,
) -> None:
    tool = DeletePathTool(host=control)

    to_trash = decide_grade(tool, {"path": _REPORT}, after_external_content=False)
    forever = decide_grade(tool, {"path": _REPORT, "permanent": True}, after_external_content=False)

    assert to_trash.grade is PermissionGrade.REVERSIBLE
    assert forever.grade is PermissionGrade.IRREVERSIBLE
    assert forever.reasons == (REASON_PERMANENT,)


# ── 요약 ─────────────────────────────────────────────────


async def test_delete_summary_names_the_real_target_and_counts_its_files(
    control: HostControlService, agent: FakeAgentLink
) -> None:
    tool = DeletePathTool(host=control)
    folder = FileInspectData(
        path="C:\\Users\\me\\Documents\\옛 자료", exists=True, is_folder=True, file_count=128
    )

    summarizing = asyncio.create_task(tool.summarize({"path": "~/Documents/옛 자료"}))
    request = await _answer(agent, folder)
    summary = await summarizing

    assert request["command"] == COMMAND_FILES_INSPECT
    assert request["arguments"] == {"path": "~/Documents/옛 자료"}
    assert summary.title == "파일 지우기"
    assert summary.target == "C:\\Users\\me\\Documents\\옛 자료"
    assert summary.impact == (
        "폴더와 그 안의 파일 128개를 휴지통으로 옮깁니다. 휴지통에서 되살릴 수 있습니다."
    )


async def test_delete_summary_says_when_it_cannot_be_undone(
    control: HostControlService, agent: FakeAgentLink
) -> None:
    tool = DeletePathTool(host=control)
    file = FileInspectData(path=_REPORT, exists=True, file_count=1, size_bytes=2048)
    huge = FileInspectData(
        path="D:\\자료", exists=True, is_folder=True, file_count=10_000, is_count_capped=True
    )

    summarizing = asyncio.create_task(tool.summarize({"path": _REPORT, "permanent": True}))
    await _answer(agent, file)
    one = await summarizing
    summarizing = asyncio.create_task(tool.summarize({"path": "D:\\자료", "permanent": True}))
    await _answer(agent, huge)
    many = await summarizing

    assert one.impact == "파일을 영구히 지웁니다. 되돌릴 수 없습니다."
    assert many.impact == "폴더와 그 안의 파일 10000개 이상을 영구히 지웁니다. 되돌릴 수 없습니다."


async def test_delete_summary_fails_when_the_target_is_missing(
    control: HostControlService, agent: FakeAgentLink
) -> None:
    tool = DeletePathTool(host=control)

    summarizing = asyncio.create_task(tool.summarize({"path": "~/없음.txt"}))
    await _answer(agent, FileInspectData(path="C:\\Users\\me\\없음.txt", exists=False))

    with pytest.raises(ToolError, match="찾을 수 없습니다: C:"):
        await summarizing


async def test_summaries_name_what_is_opened_and_moved(control: HostControlService) -> None:
    opening = await OpenPathTool(host=control).summarize({"path": "~/setup.exe"})
    document = await OpenPathTool(host=control).summarize({"path": _REPORT})
    moving = await MovePathTool(host=control).summarize(
        {"source": "~/a.txt", "destination": "~/Documents"}
    )

    assert (opening.target, opening.impact) == (
        "~/setup.exe",
        "프로그램이나 스크립트가 실행됩니다.",
    )
    assert (document.target, document.impact) == (_REPORT, None)
    assert moving.target == "~/a.txt → ~/Documents"


# ── 실행 ─────────────────────────────────────────────────


async def test_find_files_lists_paths_with_size_and_local_time(
    control: HostControlService, agent: FakeAgentLink
) -> None:
    tool = FindFilesTool(host=control, timezone="Asia/Seoul")
    found = FileSearchData(
        root="C:\\Users\\me",
        items=[
            FileEntry(
                path="C:\\Users\\me\\Documents\\보고서",
                is_folder=True,
                modified_at=datetime(2026, 11, 30, 15, 5, tzinfo=UTC),
            ),
            FileEntry(
                path=_REPORT,
                is_folder=False,
                size_bytes=1536,
                modified_at=datetime(2026, 12, 1, 0, 30, tzinfo=UTC),
            ),
        ],
        is_truncated=True,
    )

    output, request = await _run(tool, {"query": "보고서", "kind": "any", "limit": 2}, agent, found)

    assert request["command"] == COMMAND_FILES_SEARCH
    assert request["arguments"] == {"query": "보고서", "root": None, "kind": "any", "limit": 2}
    assert output.text == (
        "[찾은 곳] C:\\Users\\me\n"
        "1. [폴더] C:\\Users\\me\\Documents\\보고서 (바뀐 때 2026-12-01 00:05)\n"
        f"2. {_REPORT} (1.5KB, 바뀐 때 2026-12-01 09:30)\n"
        "더 있을 수 있습니다. 찾는 말을 좁히거나 폴더를 정해 다시 찾으세요."
    )
    assert output.summary == "2건"


async def test_find_files_says_so_when_nothing_matches(
    control: HostControlService, agent: FakeAgentLink
) -> None:
    tool = FindFilesTool(host=control, timezone="Asia/Seoul")

    output, request = await _run(
        tool, {"query": "*.hwp", "folder": "D:\\자료"}, agent, FileSearchData(root="D:\\자료")
    )

    assert request["arguments"] == {
        "query": "*.hwp",
        "root": "D:\\자료",
        "kind": "any",
        "limit": 20,
    }
    assert output.text == '"*.hwp"에 맞는 이름을 찾지 못했습니다(찾은 곳: D:\\자료).'
    assert output.summary == "0건"


async def test_find_files_without_a_query_lists_the_folder(
    control: HostControlService, agent: FakeAgentLink
) -> None:
    tool = FindFilesTool(host=control, timezone="Asia/Seoul")

    _output, request = await _run(
        tool, {"query": "", "folder": "C:\\Agent\\_check"}, agent, FileSearchData(root="C:\\")
    )

    # 찾는 말 없이 폴더만 주면 그 안의 이름을 모두 찾습니다.
    assert request["arguments"]["query"] == "*"
    assert request["arguments"]["root"] == "C:\\Agent\\_check"


async def test_find_files_without_query_or_folder_says_how_to_call_it(
    control: HostControlService, agent: FakeAgentLink
) -> None:
    tool = FindFilesTool(host=control, timezone="Asia/Seoul")

    output = await tool.run({"query": "  "}, _CONTEXT)

    # 호스트에 보내지 않고, 다시 부를 때 고칠 것을 알립니다.
    assert output.is_error
    assert "folder" in output.text
    assert agent.pending_kinds() == []


async def test_open_create_move_copy_delete_send_their_commands(
    control: HostControlService, agent: FakeAgentLink
) -> None:
    done = FileChangeData(path="C:\\Users\\me\\결과", file_count=3)
    calls: list[tuple[Tool, dict[str, Any], str, dict[str, Any], str]] = [
        (
            OpenPathTool(host=control),
            {"path": "~/a.txt"},
            COMMAND_FILES_OPEN,
            {"path": "~/a.txt"},
            "열었습니다: C:\\Users\\me\\결과",
        ),
        (
            CreateFolderTool(host=control),
            {"path": "~/여행"},
            COMMAND_FILES_CREATE,
            {"path": "~/여행", "is_folder": True, "text": ""},
            "폴더를 만들었습니다: C:\\Users\\me\\결과",
        ),
        (
            CreateTextFileTool(host=control),
            {"path": "~/메모.txt", "text": "우유\n달걀"},
            COMMAND_FILES_CREATE,
            {"path": "~/메모.txt", "is_folder": False, "text": "우유\n달걀"},
            "파일을 만들었습니다: C:\\Users\\me\\결과",
        ),
        (
            MovePathTool(host=control),
            {"source": "~/a", "destination": "~/b"},
            COMMAND_FILES_MOVE,
            {"source": "~/a", "destination": "~/b"},
            "옮겼습니다: C:\\Users\\me\\결과 (파일 3개)",
        ),
        (
            CopyPathTool(host=control),
            {"source": "~/a", "destination": "~/b"},
            COMMAND_FILES_COPY,
            {"source": "~/a", "destination": "~/b"},
            "복사했습니다: C:\\Users\\me\\결과 (파일 3개)",
        ),
        (
            DeletePathTool(host=control),
            {"path": "~/a"},
            COMMAND_FILES_DELETE,
            {"path": "~/a", "permanent": False},
            "휴지통으로 옮겼습니다: C:\\Users\\me\\결과 (파일 3개)",
        ),
        (
            DeletePathTool(host=control),
            {"path": "~/a", "permanent": True},
            COMMAND_FILES_DELETE,
            {"path": "~/a", "permanent": True},
            "영구히 지웠습니다: C:\\Users\\me\\결과 (파일 3개)",
        ),
    ]

    for tool, arguments, command, sent, text in calls:
        output, request = await _run(tool, arguments, agent, done)

        assert request["command"] == command
        assert request["arguments"] == sent
        assert output.text == text
        assert not output.is_error


async def test_long_file_work_is_given_more_time_than_the_agent_gets(
    control: HostControlService, agent: FakeAgentLink
) -> None:
    done = FileChangeData(path="D:\\백업\\사진", file_count=4000)
    tool = CopyPathTool(host=control)

    _output, request = await _run(
        tool, {"source": "~/사진", "destination": "D:\\백업"}, agent, done
    )

    assert tool.spec.timeout_seconds is not None
    assert request["timeout_seconds"] < tool.spec.timeout_seconds
    assert OpenPathTool(host=control).spec.timeout_seconds is None


async def test_a_refusal_from_the_agent_reaches_the_model_with_its_reason(
    control: HostControlService, agent: FakeAgentLink
) -> None:
    tool = MovePathTool(host=control)
    running = asyncio.create_task(
        tool.run({"source": "~/a.txt", "destination": "~/b.txt"}, _CONTEXT)
    )
    request = await agent.receive()
    refusal = ControlResult(
        ok=False,
        error_code=ControlErrorCode.FAILED,
        error_detail="같은 이름이 이미 있어 하지 않았습니다: C:\\Users\\me\\b.txt",
    )

    await agent.send(KIND_CONTROL_RESULT, refusal, reply_to=request.id)

    with pytest.raises(ToolError, match=r"옮기지 못했습니다\. 같은 이름이 이미 있어"):
        await running


async def test_file_tools_say_why_when_the_agent_is_away(control: HostControlService) -> None:
    with pytest.raises(ToolError, match="파일을 찾지 못했습니다"):
        await FindFilesTool(host=control, timezone="Asia/Seoul").run({"query": "a"}, _CONTEXT)
    with pytest.raises(ToolError, match="지울 것을 알아보지 못했습니다"):
        await DeletePathTool(host=control).summarize({"path": "~/a.txt"})


@pytest.mark.parametrize(
    ("request_text", "is_sent_back"),
    [
        ("메모장 열고 할 일 목록이라고 쓰고 다음 줄에 청소라고 써줘", True),
        ("메모장 켜서 안녕이라고 적어줘", True),
        ("바탕화면에 할일.txt 파일 만들어서 청소라고 적어줘", False),
        ("메모장 열고 메모라고 쓴 다음 바탕화면에 저장해줘", False),
        ("할 일 목록 파일로 만들어 줘", False),
    ],
)
def test_a_file_made_when_asked_to_write_in_an_opened_window_is_sent_back(
    control: HostControlService, request_text: str, is_sent_back: bool
) -> None:
    tool = CreateTextFileTool(host=control)

    # "메모장 열고 ○○라고 써"는 창에 적는 일이므로 파일을 만들지 않고 돌려보냅니다.
    reason = tool.mismatch({"path": "C:\\a\\할일.txt", "text": "청소"}, request_text)
    assert (reason is not None) is is_sent_back


@pytest.mark.parametrize(
    ("request_text", "arguments", "fitted"),
    [
        (
            "바탕화면에 있는 파일 목록 보여줘",
            {"kind": "any"},
            {"kind": "any", "folder": "~/Desktop"},
        ),
        ("다운로드 폴더에 뭐 있어?", {}, {"folder": "~/Downloads"}),
        # 찾는 말이나 폴더가 있으면 그대로 둡니다.
        ("바탕화면에서 보고서 찾아줘", {"query": "보고서"}, {"query": "보고서"}),
        ("파일 목록 보여줘", {}, {}),
    ],
)
def test_a_well_known_folder_the_user_named_is_filled_in(
    control: HostControlService,
    request_text: str,
    arguments: dict[str, Any],
    fitted: dict[str, Any],
) -> None:
    tool = FindFilesTool(host=control, timezone="Asia/Seoul")

    assert tool.fit_to_request(arguments, request_text) == fitted
