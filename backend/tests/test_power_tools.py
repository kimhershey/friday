"""
@file test_power_tools.py
@description 전원 도구(SVC-BLT-06)의 등급, 승인 내용, 호스트 에이전트에 보내는 명령과 결과의 글을 확인합니다(PW-01, PW-06).
@module backend.tests.test_power_tools

테스트가 호스트 에이전트 노릇을 합니다. 실제 PC를 잠그거나 끄지 않습니다.
"""

import asyncio
from collections.abc import AsyncIterator
from datetime import UTC, datetime, time
from typing import Any

import pytest
from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncEngine

from backend.app.services.host_connection_service import HostConnectionService
from backend.app.services.host_control_service import HostControlService
from backend.app.services.schedule_service import ScheduleService
from backend.app.services.tool_grading import decide_grade
from backend.app.tools.base import ActionSummary, ToolContext, ToolError, ToolOutput
from backend.app.tools.power_tools import REASON_SHUTDOWN, REASON_SUSPEND, ControlPowerTool
from backend.tests.conftest import build_test_settings
from backend.tests.voice_fakes import FakeAgentLink
from shared.db.engine import SessionFactory, create_engine, create_session_factory, session_scope
from shared.db.repositories.schedules_repository import SchedulesRepository
from shared.db.tables.schedules import ScheduleRow
from shared.domain.jobs import JobKind
from shared.domain.tools import ExecutionLocation, PermissionGrade, RequestChannel, ToolGroup
from shared.protocol.host_control import (
    CAPABILITY_CONTROL,
    COMMAND_APPS_RUNNING,
    COMMAND_POWER_RUN,
    KIND_CONTROL_RESULT,
    AppRunningData,
    ControlErrorCode,
    ControlResult,
    PowerAction,
    PowerData,
    RunningApp,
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
def tool(host: HostConnectionService) -> ControlPowerTool:
    # 바로 하는 동작은 예약을 쓰지 않으므로, 닿지 않는 DB의 예약 서비스를 넘깁니다.
    unused = create_session_factory(create_engine(build_test_settings().database))
    schedules = ScheduleService(session_factory=unused, timezone="Asia/Seoul")
    return ControlPowerTool(host=HostControlService(host=host), schedules=schedules)


@pytest.fixture
async def agent(host: HostConnectionService) -> AsyncIterator[FakeAgentLink]:
    """명령을 받을 수 있다고 알린 시험용 호스트 에이전트."""
    link = FakeAgentLink()
    serving = asyncio.create_task(host.serve(link))
    await link.hello(capabilities=(CAPABILITY_CONTROL,))
    yield link
    link.disconnect()
    await serving


async def _ran(
    tool: ControlPowerTool, action: str, agent: FakeAgentLink, result: PowerData
) -> tuple[dict[str, Any], ToolOutput]:
    """도구를 한 번 돌리고, 호스트 에이전트가 받은 요청과 도구가 낸 결과를 돌려줍니다."""
    running = asyncio.create_task(tool.run({"action": action}, _CONTEXT))
    request = await agent.receive()
    await agent.send(
        KIND_CONTROL_RESULT,
        ControlResult(ok=True, data=result.model_dump(mode="json")),
        reply_to=request.id,
    )
    return request.payload, await running


async def _summarized(
    tool: ControlPowerTool, action: str, agent: FakeAgentLink, apps: list[RunningApp]
) -> tuple[dict[str, Any], ActionSummary]:
    """승인 내용을 만들게 하고, 그때 호스트 에이전트가 받은 요청과 승인 내용을 돌려줍니다."""
    summarizing = asyncio.create_task(tool.summarize({"action": action}))
    request = await agent.receive()
    await agent.send(
        KIND_CONTROL_RESULT,
        ControlResult(ok=True, data=AppRunningData(apps=apps).model_dump(mode="json")),
        reply_to=request.id,
    )
    return request.payload, await summarizing


# ── 등급 ─────────────────────────────────────────────────────


def test_the_tool_is_a_light_host_tool_closed_to_read_only_schedules(
    tool: ControlPowerTool,
) -> None:
    spec = tool.spec

    assert (spec.name, spec.base_grade, spec.group) == (
        "control_power",
        PermissionGrade.LIGHT,
        ToolGroup.POWER,
    )
    assert spec.location is ExecutionLocation.HOST_AGENT
    assert not spec.unattended_allowed


@pytest.mark.parametrize(
    ("action", "grade", "reasons"),
    [
        ("lock", PermissionGrade.LIGHT, ()),
        ("sleep", PermissionGrade.REVERSIBLE, (REASON_SUSPEND,)),
        ("hibernate", PermissionGrade.REVERSIBLE, (REASON_SUSPEND,)),
        ("shutdown", PermissionGrade.REVERSIBLE, (REASON_SHUTDOWN,)),
        ("restart", PermissionGrade.REVERSIBLE, (REASON_SHUTDOWN,)),
        # 알 수 없는 동작은 낮은 등급으로 지나가지 않습니다(실행에서 거절).
        ("explode", PermissionGrade.REVERSIBLE, (REASON_SHUTDOWN,)),
    ],
)
def test_everything_but_locking_needs_approval(
    tool: ControlPowerTool, action: str, grade: PermissionGrade, reasons: tuple[str, ...]
) -> None:
    decided = decide_grade(tool, {"action": action}, after_external_content=False)

    assert (decided.grade, decided.reasons) == (grade, reasons)


def test_locking_after_outside_content_needs_approval(tool: ControlPowerTool) -> None:
    # 웹 페이지 같은 바깥의 글을 읽은 뒤에는 잠금도 승인을 받습니다(SEC-03).
    decided = decide_grade(tool, {"action": "lock"}, after_external_content=True)

    assert decided.grade is PermissionGrade.REVERSIBLE


# ── 승인 내용 (PW-06) ─────────────────────────────────────


@pytest.mark.parametrize(("action", "title"), [("shutdown", "PC 종료"), ("restart", "PC 재시작")])
async def test_shutdown_and_restart_name_the_open_programs(
    tool: ControlPowerTool, agent: FakeAgentLink, action: str, title: str
) -> None:
    apps = [
        RunningApp(name="notepad.exe", title="*제목 없음 - 메모장", is_foreground=True),
        RunningApp(name="WINWORD.EXE", title="보고서.docx - Word"),
    ]

    request, summary = await _summarized(tool, action, agent, apps)

    assert request["command"] == COMMAND_APPS_RUNNING
    assert summary.title == title
    assert summary.impact == (
        "열려 있는 프로그램 2개(*제목 없음 - 메모장, 보고서.docx - Word)가 닫힙니다. "
        "저장하지 않은 작업은 잃을 수 있습니다."
    )


async def test_many_open_programs_are_counted_and_long_titles_are_cut(
    tool: ControlPowerTool, agent: FakeAgentLink
) -> None:
    long_title = "2026년 4분기 사업 계획과 예산 검토 회의 자료 최종본.pptx - PowerPoint"
    apps = [
        RunningApp(name="POWERPNT.EXE", title=long_title),
        RunningApp(name="chrome.exe", title="뉴스 - Chrome", window_count=2),
        # 창의 제목이 없으면 프로그램의 이름을 적습니다.
        RunningApp(name="Code.exe", title=""),
        RunningApp(name="notepad.exe", title="메모장"),
        RunningApp(name="explorer.exe", title="다운로드"),
    ]

    _, summary = await _summarized(tool, "shutdown", agent, apps)

    assert summary.impact is not None
    assert summary.impact.startswith(
        "열려 있는 프로그램 5개(2026년 4분기 사업 계획과 예산 검토 회의 자료…, 뉴스 - Chrome, "
        "Code.exe 외 2개)가 닫힙니다."
    )


class _FakeJobs:
    """끝나지 않은 작업을 정해 둔 대로 내주는 가짜. 오류를 주면 읽다가 실패합니다."""

    def __init__(self, kinds: list[JobKind], error: Exception | None = None) -> None:
        self._kinds = kinds
        self._error = error

    async def kinds(self) -> list[JobKind]:
        if self._error is not None:
            raise self._error
        return list(self._kinds)


def _tool_with_jobs(host: HostConnectionService, jobs: _FakeJobs) -> ControlPowerTool:
    unused = create_session_factory(create_engine(build_test_settings().database))
    schedules = ScheduleService(session_factory=unused, timezone="Asia/Seoul")
    return ControlPowerTool(host=HostControlService(host=host), schedules=schedules, jobs=jobs)


async def test_shutdown_also_names_the_jobs_friday_is_doing(
    host: HostConnectionService, agent: FakeAgentLink
) -> None:
    kinds = [JobKind.MODEL_IMPORT, JobKind.BACKUP]
    tool = _tool_with_jobs(host, _FakeJobs(kinds))

    _, summary = await _summarized(tool, "shutdown", agent, [])

    assert summary.impact == (
        "열려 있는 프로그램은 없습니다. 프라이데이가 하던 작업 2개(모델 가져오기, 백업)도 도중에 멈춥니다."
    )


async def test_many_jobs_are_counted_and_only_the_first_few_are_named(
    host: HostConnectionService, agent: FakeAgentLink
) -> None:
    kinds = [JobKind.MODEL_IMPORT, JobKind.MODEL_EVAL, JobKind.DATASET_EXPORT, JobKind.BACKUP]
    tool = _tool_with_jobs(host, _FakeJobs(kinds))

    _, summary = await _summarized(tool, "restart", agent, [])

    assert summary.impact is not None
    assert summary.impact.endswith(
        "프라이데이가 하던 작업 4개(모델 가져오기, 모델 평가, 학습 데이터 묶음 만들기 외 1개)도 도중에 멈춥니다."
    )


async def test_jobs_that_cannot_be_read_do_not_stop_the_approval(
    host: HostConnectionService, agent: FakeAgentLink
) -> None:
    tool = _tool_with_jobs(host, _FakeJobs([], error=OSError("DB에 닿지 못함")))

    _, summary = await _summarized(tool, "shutdown", agent, [])

    assert summary.impact == "열려 있는 프로그램은 없습니다."


async def test_sleep_does_not_look_at_the_jobs(host: HostConnectionService) -> None:
    # 절전에서는 하던 작업이 그대로 남으므로 작업을 읽지 않습니다.
    tool = _tool_with_jobs(host, _FakeJobs([], error=AssertionError("읽으면 안 됩니다")))

    summary = await tool.summarize({"action": "sleep"})

    assert summary.impact == "깨울 때까지 프라이데이도 멈춥니다. 하던 작업은 그대로 남습니다."


async def test_no_open_programs_is_said_plainly(
    tool: ControlPowerTool, agent: FakeAgentLink
) -> None:
    _, summary = await _summarized(tool, "restart", agent, [])

    assert summary.impact == "열려 있는 프로그램은 없습니다."


async def test_when_open_programs_cannot_be_read_it_says_so(
    tool: ControlPowerTool, agent: FakeAgentLink
) -> None:
    summarizing = asyncio.create_task(tool.summarize({"action": "shutdown"}))
    request = await agent.receive()
    refusal = ControlResult(
        ok=False,
        error_code=ControlErrorCode.UNSUPPORTED,
        error_detail="이 PC의 호스트 에이전트가 할 수 없는 명령입니다: apps.running",
    )
    await agent.send(KIND_CONTROL_RESULT, refusal, reply_to=request.id)

    summary = await summarizing

    # 알아보지 못했는데 없다고 하지 않습니다.
    assert summary.title == "PC 종료"
    assert summary.impact == (
        "열려 있는 프로그램을 확인하지 못했습니다. 저장하지 않은 작업이 없는지 확인해 주십시오."
    )


async def test_without_a_host_agent_the_summary_still_comes(tool: ControlPowerTool) -> None:
    summary = await tool.summarize({"action": "shutdown"})

    assert summary.impact is not None
    assert summary.impact.startswith("열려 있는 프로그램을 확인하지 못했습니다.")


@pytest.mark.parametrize(
    ("action", "title", "impact"),
    [
        ("lock", "화면 잠금", None),
        ("sleep", "PC 절전", "깨울 때까지 프라이데이도 멈춥니다. 하던 작업은 그대로 남습니다."),
        (
            "hibernate",
            "PC 최대 절전",
            "깨울 때까지 프라이데이도 멈춥니다. 하던 작업은 그대로 남습니다.",
        ),
    ],
)
async def test_actions_that_keep_the_work_do_not_ask_the_host(
    tool: ControlPowerTool, agent: FakeAgentLink, action: str, title: str, impact: str | None
) -> None:
    summary = await tool.summarize({"action": action})

    assert (summary.title, summary.impact) == (title, impact)
    assert agent.pending_kinds() == []


async def test_unknown_action_still_gets_a_summary(tool: ControlPowerTool) -> None:
    summary = await tool.summarize({"action": "explode"})

    assert (summary.title, summary.target) == ("전원 제어", "explode")


# ── 수행 ─────────────────────────────────────────────────────


async def test_lock_is_reported_as_done(tool: ControlPowerTool, agent: FakeAgentLink) -> None:
    request, output = await _ran(tool, "lock", agent, PowerData(action=PowerAction.LOCK))

    assert request["command"] == COMMAND_POWER_RUN
    assert request["arguments"] == {"action": "lock"}
    assert (output.text, output.summary) == ("화면을 잠갔습니다.", "화면 잠금")


@pytest.mark.parametrize(
    ("action", "said", "summary"),
    [
        ("sleep", "8초 뒤에 PC를 절전으로 보냅니다.", "PC 절전 · 8초 뒤에"),
        ("hibernate", "8초 뒤에 PC를 최대 절전으로 보냅니다.", "PC 최대 절전 · 8초 뒤에"),
        ("shutdown", "8초 뒤에 PC를 끕니다.", "PC 종료 · 8초 뒤에"),
        ("restart", "8초 뒤에 PC를 다시 시작합니다.", "PC 재시작 · 8초 뒤에"),
    ],
)
async def test_other_actions_say_when_they_will_happen(
    tool: ControlPowerTool, agent: FakeAgentLink, action: str, said: str, summary: str
) -> None:
    accepted = PowerData(action=PowerAction(action), delay_seconds=8)

    request, output = await _ran(tool, action, agent, accepted)

    assert request["arguments"] == {"action": action}
    assert output.text.startswith(said)
    # 한 척하지 않게, 멈출 수 있다는 것과 더 하지 말라는 것을 모델에 알립니다.
    assert "저장할지 묻는 프로그램이 있으면 거기서 멈출 수 있습니다" in output.text
    assert "다른 도구를 쓰지 말고" in output.text
    assert output.summary == summary


async def test_no_grace_is_said_as_soon(tool: ControlPowerTool, agent: FakeAgentLink) -> None:
    accepted = PowerData(action=PowerAction.SHUTDOWN, delay_seconds=0)

    _, output = await _ran(tool, "shutdown", agent, accepted)

    assert output.text.startswith("곧 PC를 끕니다.")


async def test_unknown_action_is_refused_before_asking(
    tool: ControlPowerTool, agent: FakeAgentLink
) -> None:
    with pytest.raises(ToolError, match="action은 lock, sleep, hibernate, shutdown, restart"):
        await tool.run({"action": "explode"}, _CONTEXT)

    assert agent.pending_kinds() == []


async def test_what_this_pc_cannot_do_is_passed_on(
    tool: ControlPowerTool, agent: FakeAgentLink
) -> None:
    running = asyncio.create_task(tool.run({"action": "hibernate"}, _CONTEXT))
    request = await agent.receive()
    refusal = ControlResult(
        ok=False,
        error_code=ControlErrorCode.UNSUPPORTED,
        error_detail="이 PC는 최대 절전을 쓸 수 없습니다.",
    )
    await agent.send(KIND_CONTROL_RESULT, refusal, reply_to=request.id)

    with pytest.raises(ToolError, match=r"전원 동작을 하지 못했습니다\. 이 PC는 최대 절전을"):
        await running


# ── 나중에 하기 (PW-01) ───────────────────────────────────────


@pytest.fixture
async def session_factory(db_engine: AsyncEngine) -> AsyncIterator[SessionFactory]:
    factory = create_session_factory(db_engine)
    async with session_scope(factory) as session:
        await session.execute(delete(ScheduleRow))
    yield factory
    async with session_scope(factory) as session:
        await session.execute(delete(ScheduleRow))


@pytest.fixture
def scheduling_tool(
    host: HostConnectionService, session_factory: SessionFactory
) -> ControlPowerTool:
    """지금 시각을 서울의 2026년 12월 1일 화요일 오후 6시로 고정한 전원 도구."""
    schedules = ScheduleService(
        session_factory=session_factory, timezone="Asia/Seoul", now=lambda: _CONTEXT.now
    )
    return ControlPowerTool(
        host=HostControlService(host=host), schedules=schedules, now=lambda: _CONTEXT.now
    )


@pytest.mark.db
async def test_a_later_shutdown_is_kept_as_a_schedule_and_nothing_happens_now(
    scheduling_tool: ControlPowerTool, agent: FakeAgentLink, session_factory: SessionFactory
) -> None:
    arguments = {"action": "shutdown", "when": "30분 뒤"}

    summary = await scheduling_tool.summarize(arguments)
    output = await scheduling_tool.run(arguments, _CONTEXT)

    # 승인 내용에 언제 하는지와, 그 시각에는 다시 묻지 않음을 적습니다.
    assert (summary.title, summary.target) == ("PC 종료 예약", "12월 1일 화요일 오후 6시 30분")
    assert summary.impact is not None
    assert "다시 묻지 않고" in summary.impact
    assert "취소" in summary.impact

    # 호스트 에이전트에는 아무것도 시키지 않고, 전원 예약 하나를 남깁니다.
    assert agent.pending_kinds() == []
    async with session_scope(session_factory) as session:
        [row] = await SchedulesRepository(session).list_rows()
    assert (row.kind, row.title, row.command) == ("power", "PC 종료", "shutdown")
    assert (row.repeat, row.wakes_pc, row.missed_policy) == ("once", False, "skip")
    assert row.next_run_at == datetime(2026, 12, 1, 9, 30, tzinfo=UTC)
    assert str(row.id) in output.text
    assert "delete_schedule" in output.text
    assert output.summary == "PC 종료 예약 · 12월 1일 화요일 오후 6시 30분"


@pytest.mark.db
async def test_a_later_action_needs_the_same_approval_as_doing_it_now(
    scheduling_tool: ControlPowerTool,
) -> None:
    later_shutdown = {"action": "shutdown", "when": "30분 뒤"}
    later_lock = {"action": "lock", "when": "10분 뒤"}

    shutdown = decide_grade(scheduling_tool, later_shutdown, after_external_content=False)
    lock = decide_grade(scheduling_tool, later_lock, after_external_content=False)

    assert shutdown.grade is PermissionGrade.REVERSIBLE
    assert lock.grade is PermissionGrade.LIGHT


@pytest.mark.db
@pytest.mark.parametrize("when", ["언젠가", "2월 30일 오전 9시"])
async def test_a_time_that_cannot_be_read_is_refused(
    scheduling_tool: ControlPowerTool, session_factory: SessionFactory, when: str
) -> None:
    with pytest.raises(ToolError, match="읽지 못했습니다"):
        await scheduling_tool.run({"action": "shutdown", "when": when}, _CONTEXT)

    async with session_scope(session_factory) as session:
        assert await SchedulesRepository(session).list_rows() == []


# ── 깨울 예약이 있을 때의 종료 (PW-02) ─────────────────────────────

# 서울의 2026년 12월 2일 수요일 오전 7시. 도구의 지금(12월 1일 오후 6시)보다 뒤입니다.
_ALARM_AT = datetime(2026, 12, 1, 22, 0, tzinfo=UTC)
_REPLACED = (
    "12월 2일 수요일 오전 7시에 PC를 깨워야 하는 '기상' 예약이 있어, "
    "완전히 끄지 않고 최대 절전으로 내립니다."
)


async def _add_alarm(factory: SessionFactory, **values: Any) -> None:
    """내일 아침 7시에 PC를 깨워 울리는 알람을 바탕으로 예약 하나를 넣습니다."""
    defaults: dict[str, Any] = {
        "kind": "alarm",
        "title": "기상",
        "repeat": "daily",
        "at_time": time(7),
        "weekdays": [],
        "wakes_pc": True,
        "next_run_at": _ALARM_AT,
    }
    async with session_scope(factory) as session:
        await SchedulesRepository(session).add(ScheduleRow(**{**defaults, **values}))


async def _answer(agent: FakeAgentLink, result: PowerData | ControlErrorCode) -> dict[str, Any]:
    """호스트 에이전트가 받은 전원 명령 하나에 답하고, 받은 인자를 돌려줍니다."""
    request = await agent.receive()
    assert request.payload["command"] == COMMAND_POWER_RUN
    if isinstance(result, PowerData):
        reply = ControlResult(ok=True, data=result.model_dump(mode="json"))
    else:
        reply = ControlResult(ok=False, error_code=result, error_detail="할 수 없습니다.")
    await agent.send(KIND_CONTROL_RESULT, reply, reply_to=request.id)
    arguments: dict[str, Any] = request.payload["arguments"]
    return arguments


@pytest.mark.db
async def test_shutdown_becomes_hibernation_when_an_alarm_must_wake_the_pc(
    scheduling_tool: ControlPowerTool, agent: FakeAgentLink, session_factory: SessionFactory
) -> None:
    await _add_alarm(session_factory)

    # 승인 내용에 까닭을 적습니다. 프로그램이 닫히지 않으므로 열려 있는 프로그램은 알아보지 않습니다.
    summary = await scheduling_tool.summarize({"action": "shutdown"})
    assert summary.title == "PC 종료"
    assert summary.impact == f"{_REPLACED} 열려 있는 프로그램은 그대로 남습니다."
    assert agent.pending_kinds() == []

    running = asyncio.create_task(scheduling_tool.run({"action": "shutdown"}, _CONTEXT))
    sent = await _answer(agent, PowerData(action=PowerAction.HIBERNATE, delay_seconds=8))
    output = await running

    assert sent == {"action": "hibernate"}
    assert output.text.startswith(f"8초 뒤에 PC를 최대 절전으로 보냅니다. {_REPLACED}")
    assert "이 까닭도 함께 알리세요" in output.text
    assert output.summary == "PC 최대 절전 · 8초 뒤에"


@pytest.mark.db
async def test_a_pc_without_hibernation_sleeps_instead(
    scheduling_tool: ControlPowerTool, agent: FakeAgentLink, session_factory: SessionFactory
) -> None:
    await _add_alarm(session_factory)

    running = asyncio.create_task(scheduling_tool.run({"action": "shutdown"}, _CONTEXT))
    first = await _answer(agent, ControlErrorCode.UNSUPPORTED)
    second = await _answer(agent, PowerData(action=PowerAction.SLEEP, delay_seconds=8))
    output = await running

    assert (first, second) == ({"action": "hibernate"}, {"action": "sleep"})
    assert "최대 절전을 쓸 수 없어, 완전히 끄지 않고 절전으로 내립니다." in output.text
    assert output.summary == "PC 절전 · 8초 뒤에"


@pytest.mark.db
async def test_a_pc_that_can_do_neither_is_shut_down_with_a_warning(
    scheduling_tool: ControlPowerTool, agent: FakeAgentLink, session_factory: SessionFactory
) -> None:
    await _add_alarm(session_factory)

    running = asyncio.create_task(scheduling_tool.run({"action": "shutdown"}, _CONTEXT))
    tried = [
        await _answer(agent, ControlErrorCode.UNSUPPORTED),
        await _answer(agent, ControlErrorCode.UNSUPPORTED),
        await _answer(agent, PowerData(action=PowerAction.SHUTDOWN, delay_seconds=8)),
    ]
    output = await running

    assert [sent["action"] for sent in tried] == ["hibernate", "sleep", "shutdown"]
    assert "완전히 끕니다. 12월 2일 수요일 오전 7시의 '기상' 예약은 PC를 직접 켜야" in output.text
    assert output.summary == "PC 종료 · 8초 뒤에"


@pytest.mark.db
async def test_another_failure_of_hibernation_is_not_covered_up(
    scheduling_tool: ControlPowerTool, agent: FakeAgentLink, session_factory: SessionFactory
) -> None:
    await _add_alarm(session_factory)

    running = asyncio.create_task(scheduling_tool.run({"action": "shutdown"}, _CONTEXT))
    await _answer(agent, ControlErrorCode.FAILED)

    # 쓸 수 없는 것이 아니라 하다가 실패한 것이면, 다른 동작으로 넘어가지 않고 알립니다.
    with pytest.raises(ToolError, match="전원 동작을 하지 못했습니다"):
        await running
    assert agent.pending_kinds() == []


@pytest.mark.db
@pytest.mark.parametrize(
    "alarm",
    [
        {"wakes_pc": False},
        {"is_enabled": False},
        # 이미 지난 시각(예약 시계가 곧 넘길 것).
        {"next_run_at": datetime(2026, 12, 1, 8, 0, tzinfo=UTC)},
    ],
)
async def test_shutdown_stays_shutdown_when_nothing_must_wake_the_pc(
    scheduling_tool: ControlPowerTool,
    agent: FakeAgentLink,
    session_factory: SessionFactory,
    alarm: dict[str, Any],
) -> None:
    await _add_alarm(session_factory, **alarm)

    running = asyncio.create_task(scheduling_tool.run({"action": "shutdown"}, _CONTEXT))
    sent = await _answer(agent, PowerData(action=PowerAction.SHUTDOWN, delay_seconds=8))
    output = await running

    assert sent == {"action": "shutdown"}
    assert "예약" not in output.text


@pytest.mark.db
@pytest.mark.parametrize("action", ["restart", "sleep", "hibernate", "lock"])
async def test_only_shutdown_is_replaced(
    scheduling_tool: ControlPowerTool,
    agent: FakeAgentLink,
    session_factory: SessionFactory,
    action: str,
) -> None:
    await _add_alarm(session_factory)

    running = asyncio.create_task(scheduling_tool.run({"action": action}, _CONTEXT))
    sent = await _answer(agent, PowerData(action=PowerAction(action), delay_seconds=0))
    output = await running

    assert sent == {"action": action}
    assert "예약" not in output.text


async def test_shutdown_still_works_when_schedules_cannot_be_read(
    tool: ControlPowerTool, agent: FakeAgentLink
) -> None:
    # 닿지 않는 DB의 예약 서비스를 쓰는 도구입니다. 사용자가 시킨 종료는 그대로 합니다.
    running = asyncio.create_task(tool.run({"action": "shutdown"}, _CONTEXT))
    sent = await _answer(agent, PowerData(action=PowerAction.SHUTDOWN, delay_seconds=8))
    output = await running

    assert sent == {"action": "shutdown"}
    assert output.summary == "PC 종료 · 8초 뒤에"


# ── 프라이데이 자신을 끄라는 말 ───────────────────────────────


@pytest.mark.parametrize(
    ("request_text", "action"),
    [
        ("프라이데이 종료", "shutdown"),
        ("프라이데이 꺼 줘", "shutdown"),
        ("프라이 데이 재시작", "restart"),
    ],
)
def test_friday_alone_does_not_turn_off_the_pc(
    tool: ControlPowerTool, request_text: str, action: str
) -> None:
    # "프라이데이 종료"로 PC가 꺼진 적이 있습니다. 승인을 묻기 전에 모델에 돌려보냅니다.
    reason = tool.mismatch({"action": action}, request_text)

    assert reason is not None
    assert "quit_friday" in reason


@pytest.mark.parametrize(
    ("request_text", "action"),
    [
        ("프라이데이, 컴퓨터 꺼 줘", "shutdown"),
        ("프라이데이 PC 재시작해", "restart"),
        ("컴퓨터 꺼 줘", "shutdown"),
        ("프라이데이 화면 잠가 줘", "lock"),
        ("프라이데이 절전", "sleep"),
    ],
)
def test_pc_requests_pass(tool: ControlPowerTool, request_text: str, action: str) -> None:
    assert tool.mismatch({"action": action}, request_text) is None
