"""
@file test_tool_gateway.py
@description 도구 게이트웨이(SVC-TOOL)와 승인 서비스(SVC-APRV)를 실제 PostgreSQL과 시험용 도구로 확인합니다.
@module backend.tests.test_tool_gateway

확인하는 핵심: 승인 없이 2등급 이상의 동작이 수행되는 길이 없고, 모든 호출이 활동 기록에 남습니다.
"""

import asyncio
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

import pytest
from sqlalchemy.ext.asyncio import AsyncEngine

from backend.app.core.errors import ApiError
from backend.app.schemas.activities import ActivityView
from backend.app.schemas.approvals import EVENT_APPROVALS, ApprovalView, PendingApprovals
from backend.app.schemas.voice_status import EVENT_OPERATING, OperatingStatus
from backend.app.services.activity_service import ActivityQuery, ActivityService
from backend.app.services.approval_service import ApprovalService
from backend.app.services.operating_mark_service import OperatingMarkService
from backend.app.services.status_stream_service import StatusStreamService
from backend.app.services.tool_arguments import MASK
from backend.app.services.tool_gateway_service import ToolGatewayService
from backend.app.services.tool_grading import EXTERNAL_CONTENT_REASON
from backend.app.services.tool_registry import ToolRegistry
from backend.app.services.turn_progress import StepState, TurnProgress
from backend.app.tools.base import (
    GradeRaise,
    OperatedWindow,
    Tool,
    ToolContext,
    ToolError,
    ToolOutput,
)
from backend.tests.tool_fakes import FakeTool
from harness.loop.modes import ExecutionMode
from harness.loop.tools import ToolResult
from harness.messages import Source, StopReport, ToolCall, Trust
from shared.config.settings import ToolGatewaySettings
from shared.db.engine import create_session_factory
from shared.domain.tools import (
    ApprovalStatus,
    DecisionChannel,
    ExecutionLocation,
    ExecutionOutcome,
    PermissionGrade,
    RequestChannel,
    ToolGroup,
)
from shared.protocol.host_control import ScreenRect

pytestmark = pytest.mark.db

_WAIT_SECONDS = 5.0


@dataclass
class Kit:
    """게이트웨이 하나와 그 주변."""

    gateway: ToolGatewayService
    approvals: ApprovalService
    activities: ActivityService
    stream: StatusStreamService
    turn_id: str

    async def call(
        self,
        name: str,
        arguments: dict[str, Any] | None = None,
        *,
        mode: ExecutionMode = ExecutionMode.SCREEN_CHAT,
    ) -> ToolResult:
        """도구 호출 하나를 게이트웨이에 넘깁니다."""
        call = ToolCall(id=f"call_{uuid.uuid4().hex[:8]}", name=name, arguments=arguments or {})
        return await self.gateway.execute(call, turn_id=self.turn_id, mode=mode)

    async def records(self) -> list[ActivityView]:
        """이 턴이 남긴 활동 기록을 오래된 것부터 내줍니다."""
        found = await self.activities.list_activities(ActivityQuery(), limit=200, offset=0)
        mine = [item for item in found.items if item.request_text == self.turn_id]
        return list(reversed(mine))

    async def wait_for_pending(self) -> ApprovalView:
        """승인 요청이 생길 때까지 기다렸다가 내줍니다."""
        async with asyncio.timeout(_WAIT_SECONDS):
            while not self.approvals.pending:
                await asyncio.sleep(0.01)
        return self.approvals.pending[0]


def _build(
    db_engine: AsyncEngine,
    tools: list[Tool],
    *,
    approval_wait_seconds: float = _WAIT_SECONDS,
    settings: ToolGatewaySettings | None = None,
) -> Kit:
    """시험용 도구를 넣은 게이트웨이를 만듭니다."""
    session_factory = create_session_factory(db_engine)
    stream = StatusStreamService()
    approvals = ApprovalService(
        session_factory=session_factory, stream=stream, wait_seconds=approval_wait_seconds
    )
    activities = ActivityService(session_factory=session_factory)
    gateway = ToolGatewayService(
        registry=ToolRegistry(tools),
        approvals=approvals,
        activities=activities,
        settings=settings if settings is not None else ToolGatewaySettings(_env_file=None),
        operating=OperatingMarkService(stream=stream, hold_seconds=_WAIT_SECONDS),
    )
    return Kit(
        gateway=gateway,
        approvals=approvals,
        activities=activities,
        stream=stream,
        turn_id=f"turn-{uuid.uuid4().hex}",
    )


def _in_turn(kit: Kit) -> Any:
    """
    시험 턴을 엽니다. 사용자의 말 자리에 턴 번호를 적어, 테스트가 자기 기록만 골라 볼 수 있게 합니다.
    """
    return kit.gateway.turn(kit.turn_id, conversation_id=uuid.uuid4(), request_text=kit.turn_id)


def _to_irreversible(arguments: dict[str, Any]) -> GradeRaise | None:
    if arguments.get("permanent"):
        return GradeRaise(PermissionGrade.IRREVERSIBLE, "영구 삭제는 되돌릴 수 없습니다.")
    return None


# ── 바로 수행하는 등급 ──────────────────────────────────────────


@pytest.mark.parametrize("grade", [PermissionGrade.READ, PermissionGrade.LIGHT])
async def test_low_grades_run_at_once_and_are_recorded(
    db_engine: AsyncEngine, grade: PermissionGrade
) -> None:
    tool = FakeTool("open", grade, result="열었습니다.")
    kit = _build(db_engine, [tool])

    with _in_turn(kit):
        result = await kit.call("open", {"target": "메모장"})

    assert (result.text, result.is_error) == ("열었습니다.", False)
    assert (result.source, result.trust) == (Source.BUILTIN_TOOL, Trust.TRUSTED)
    assert tool.calls == [{"target": "메모장"}]
    assert tool.contexts[0].channel is RequestChannel.SCREEN
    assert kit.approvals.pending == ()

    [record] = await kit.records()
    assert record.tool_name == "open"
    assert record.title == "open 하기"
    assert record.target == "메모장"
    assert (record.base_grade, record.grade) == (int(grade), int(grade))
    assert record.outcome is ExecutionOutcome.SUCCEEDED
    assert record.approval_status is None
    assert record.result_summary == "시험 결과"
    assert record.duration_ms is not None
    assert record.request_channel is RequestChannel.SCREEN


async def test_get_activity_returns_one_record_and_refuses_unknown(
    db_engine: AsyncEngine,
) -> None:
    kit = _build(db_engine, [FakeTool("look", PermissionGrade.READ)])
    with _in_turn(kit):
        await kit.call("look")
    [record] = await kit.records()

    assert (await kit.activities.get_activity(record.id)) == record
    with pytest.raises(ApiError) as caught:
        await kit.activities.get_activity(uuid.uuid4())
    assert caught.value.code == "activity_not_found"


# ── 실행하지 않는 호출 ────────────────────────────────────────


async def test_unknown_tool_is_not_run_and_is_recorded(db_engine: AsyncEngine) -> None:
    kit = _build(db_engine, [])

    with _in_turn(kit):
        result = await kit.call("format_disk", {"token": "abc"})

    assert result.is_error
    assert "format_disk" in result.text
    [record] = await kit.records()
    assert record.outcome is ExecutionOutcome.INVALID
    assert record.arguments == {"token": MASK}


async def test_invalid_arguments_are_returned_to_the_model_without_running(
    db_engine: AsyncEngine,
) -> None:
    schema = {
        "type": "object",
        "properties": {"path": {"type": "string"}},
        "required": ["path"],
        "additionalProperties": False,
    }
    tool = FakeTool("delete", PermissionGrade.REVERSIBLE, parameters=schema)
    kit = _build(db_engine, [tool])

    with _in_turn(kit):
        result = await kit.call("delete", {"file": "a.txt"})

    assert result.is_error
    assert "path" in result.text
    assert tool.calls == []
    assert kit.approvals.pending == ()
    [record] = await kit.records()
    assert record.outcome is ExecutionOutcome.INVALID


async def test_forbidden_grade_is_refused_without_asking(db_engine: AsyncEngine) -> None:
    tool = FakeTool(
        "shell",
        PermissionGrade.REVERSIBLE,
        raise_to=lambda _a: GradeRaise(PermissionGrade.FORBIDDEN, "디스크 포맷은 금지입니다."),
    )
    kit = _build(db_engine, [tool])

    with _in_turn(kit):
        result = await kit.call("shell", {"target": "format D:"})

    assert result.is_error
    assert "디스크 포맷은 금지입니다." in result.text
    assert tool.calls == []
    assert kit.approvals.pending == ()
    [record] = await kit.records()
    assert record.outcome is ExecutionOutcome.REFUSED
    assert (record.base_grade, record.grade) == (2, 4)
    assert record.grade_reasons == ["디스크 포맷은 금지입니다."]
    assert record.approval_status is None


async def test_unattended_mode_never_asks_and_never_runs_approval_grades(
    db_engine: AsyncEngine,
) -> None:
    allowed = FakeTool("search", PermissionGrade.READ, unattended_allowed=True)
    blocked = FakeTool("open", PermissionGrade.LIGHT)
    asking = FakeTool("sleep", PermissionGrade.REVERSIBLE, unattended_allowed=True)
    kit = _build(db_engine, [allowed, blocked, asking])
    refused: list[str] = []

    with kit.gateway.turn(
        kit.turn_id, conversation_id=uuid.uuid4(), request_text=kit.turn_id, refused=refused
    ):
        results = [
            await kit.call(name, mode=ExecutionMode.UNATTENDED)
            for name in ("search", "open", "sleep")
        ]

    assert [result.is_error for result in results] == [False, True, True]
    # 무인 실행에서 거부한 결과는 턴을 멈추게 합니다. 남은 일을 하지 않습니다.
    assert [result.ends_turn for result in results] == [False, True, True]
    assert (len(allowed.calls), len(blocked.calls), len(asking.calls)) == (1, 0, 0)
    assert kit.approvals.pending == ()
    outcomes = [record.outcome for record in await kit.records()]
    assert outcomes == [
        ExecutionOutcome.SUCCEEDED,
        ExecutionOutcome.REFUSED,
        ExecutionOutcome.REFUSED,
    ]
    # 거부한 호출은 부른 쪽이 넘긴 목록에 남습니다. 무인 수행은 이것을 보고 실패로 남깁니다.
    assert len(refused) == 2
    # 모델에는 내장 도구를 모두 알려 줍니다. 등급을 넘는 호출은 위처럼 거부합니다.
    listed = await kit.gateway.list_tools(ExecutionMode.UNATTENDED, turn_id=kit.turn_id)
    assert [definition.name for definition in listed] == ["search", "open", "sleep"]
    assert len(await kit.gateway.list_tools(ExecutionMode.SCREEN_CHAT, turn_id=kit.turn_id)) == 3


async def test_missing_target_fails_before_asking(db_engine: AsyncEngine) -> None:
    tool = FakeTool("delete", PermissionGrade.IRREVERSIBLE)
    kit = _build(db_engine, [tool])

    with _in_turn(kit):
        result = await kit.call("delete", {"missing": True})

    assert (result.text, result.is_error) == ("그런 대상이 없습니다.", True)
    assert tool.calls == []
    assert kit.approvals.pending == ()
    [record] = await kit.records()
    assert record.outcome is ExecutionOutcome.FAILED


# ── 승인을 받는 등급 ──────────────────────────────────────────


@pytest.mark.parametrize("grade", [PermissionGrade.REVERSIBLE, PermissionGrade.IRREVERSIBLE])
async def test_approval_grades_wait_and_run_only_after_approval(
    db_engine: AsyncEngine, grade: PermissionGrade
) -> None:
    tool = FakeTool("delete", grade, result="지웠습니다.")
    kit = _build(db_engine, [tool])

    with _in_turn(kit):
        pending_call = asyncio.create_task(kit.call("delete", {"target": "보고서.docx"}))
        request = await kit.wait_for_pending()

        # 대답을 받기 전에는 수행하지 않습니다.
        assert tool.calls == []
        assert request.status is ApprovalStatus.PENDING
        assert (request.title, request.target, request.impact) == (
            "delete 하기",
            "보고서.docx",
            "시험용 영향",
        )
        assert request.grade == int(grade)
        assert request.request_channel is RequestChannel.SCREEN
        assert request.request_text == kit.turn_id
        assert request.expires_at > request.created_at

        decided = await kit.approvals.decide(
            request.id, is_approved=True, via=DecisionChannel.SCREEN
        )
        result = await pending_call

    assert decided.status is ApprovalStatus.APPROVED
    assert decided.decided_via is DecisionChannel.SCREEN
    assert (result.text, result.is_error) == ("지웠습니다.", False)
    assert tool.calls == [{"target": "보고서.docx"}]
    assert kit.approvals.pending == ()

    [record] = await kit.records()
    assert record.outcome is ExecutionOutcome.SUCCEEDED
    assert record.approval_status is ApprovalStatus.APPROVED
    assert record.approval_channel is DecisionChannel.SCREEN
    resolved = await kit.approvals.list_resolved(limit=100)
    stored = next(item for item in resolved.items if item.id == request.id)
    assert stored.status is ApprovalStatus.APPROVED
    assert stored.resolved_at is not None


async def test_denied_request_is_not_run(db_engine: AsyncEngine) -> None:
    tool = FakeTool("delete", PermissionGrade.REVERSIBLE)
    kit = _build(db_engine, [tool])

    with _in_turn(kit):
        pending_call = asyncio.create_task(kit.call("delete"))
        request = await kit.wait_for_pending()
        await kit.approvals.decide(request.id, is_approved=False, via=DecisionChannel.VOICE)
        result = await pending_call

    assert result.is_error
    assert "거부" in result.text
    # 정해 둔 말로 턴을 끝내, 모델이 다시 부르거나 글로 다시 묻지 않게 합니다.
    assert result.final_answer == "거부하셔서 하지 않았습니다."
    assert tool.calls == []
    [record] = await kit.records()
    assert record.outcome is ExecutionOutcome.DENIED
    assert record.approval_status is ApprovalStatus.DENIED
    assert record.approval_channel is DecisionChannel.VOICE
    assert record.duration_ms is None


async def test_unanswered_request_times_out_and_is_not_run(db_engine: AsyncEngine) -> None:
    tool = FakeTool("delete", PermissionGrade.IRREVERSIBLE)
    kit = _build(db_engine, [tool], approval_wait_seconds=0.05)

    with _in_turn(kit):
        result = await kit.call("delete")

    assert result.is_error
    assert "대답이 없어" in result.text
    # 승인 카드를 못 보고 지나쳐도 대화 판에 하지 않았다는 답이 남습니다.
    assert result.final_answer == (
        "승인 대답이 없어 하지 않았습니다. 필요하시면 다시 말씀해 주십시오."
    )
    assert tool.calls == []
    assert kit.approvals.pending == ()
    [record] = await kit.records()
    assert record.outcome is ExecutionOutcome.APPROVAL_TIMED_OUT
    assert record.approval_status is ApprovalStatus.TIMED_OUT
    assert record.approval_channel is None


async def test_a_changed_waiting_time_applies_to_requests_opened_after_it(
    db_engine: AsyncEngine,
) -> None:
    tool = FakeTool("delete", PermissionGrade.REVERSIBLE)
    kit = _build(db_engine, [tool])

    kit.approvals.set_wait_seconds(0.05)
    with _in_turn(kit):
        result = await kit.call("delete")

    assert kit.approvals.wait_seconds == 0.05
    assert "대답이 없어" in result.text
    assert tool.calls == []


async def test_a_request_keeps_the_waiting_time_it_was_opened_with(
    db_engine: AsyncEngine,
) -> None:
    tool = FakeTool("delete", PermissionGrade.REVERSIBLE)
    kit = _build(db_engine, [tool], approval_wait_seconds=0.2)

    with _in_turn(kit):
        pending_call = asyncio.create_task(kit.call("delete"))
        request = await kit.wait_for_pending()
        # 기다리는 중에 설정을 길게 바꿔도, 화면에 알린 때에 끝납니다.
        kit.approvals.set_wait_seconds(600)
        result = await asyncio.wait_for(pending_call, timeout=_WAIT_SECONDS)

    assert (request.expires_at - request.created_at).total_seconds() == pytest.approx(0.2)
    assert "대답이 없어" in result.text
    assert tool.calls == []


async def test_stopping_the_turn_cancels_the_request_and_records_it(
    db_engine: AsyncEngine,
) -> None:
    tool = FakeTool("delete", PermissionGrade.REVERSIBLE)
    kit = _build(db_engine, [tool])

    with _in_turn(kit):
        pending_call = asyncio.create_task(kit.call("delete"))
        request = await kit.wait_for_pending()
        pending_call.cancel()
        with pytest.raises(asyncio.CancelledError):
            await pending_call

    assert tool.calls == []
    assert kit.approvals.pending == ()
    [record] = await kit.records()
    assert record.outcome is ExecutionOutcome.CANCELLED
    assert record.approval_status is ApprovalStatus.CANCELLED
    # 멈춘 뒤에 온 대답은 받지 않습니다.
    with pytest.raises(ApiError) as caught:
        await kit.approvals.decide(request.id, is_approved=True, via=DecisionChannel.SCREEN)
    assert caught.value.code == "approval_already_resolved"
    assert tool.calls == []


async def test_a_request_can_be_answered_only_once(db_engine: AsyncEngine) -> None:
    tool = FakeTool("delete", PermissionGrade.REVERSIBLE)
    kit = _build(db_engine, [tool])

    with _in_turn(kit):
        pending_call = asyncio.create_task(kit.call("delete"))
        request = await kit.wait_for_pending()
        await kit.approvals.decide(request.id, is_approved=False, via=DecisionChannel.SCREEN)
        with pytest.raises(ApiError) as second:
            await kit.approvals.decide(request.id, is_approved=True, via=DecisionChannel.SCREEN)
        await pending_call

    assert second.value.status_code == 409
    assert tool.calls == []
    with pytest.raises(ApiError) as unknown:
        await kit.approvals.decide(uuid.uuid4(), is_approved=True, via=DecisionChannel.SCREEN)
    assert (unknown.value.status_code, unknown.value.code) == (404, "approval_not_found")


async def test_raised_grade_is_shown_with_its_reason(db_engine: AsyncEngine) -> None:
    tool = FakeTool("delete", PermissionGrade.REVERSIBLE, raise_to=_to_irreversible)
    kit = _build(db_engine, [tool])

    with _in_turn(kit):
        pending_call = asyncio.create_task(kit.call("delete", {"permanent": True}))
        request = await kit.wait_for_pending()
        await kit.approvals.decide(request.id, is_approved=True, via=DecisionChannel.SCREEN)
        await pending_call

    assert request.grade == 3
    assert request.grade_reason == "영구 삭제는 되돌릴 수 없습니다."
    [record] = await kit.records()
    assert (record.base_grade, record.grade) == (2, 3)
    assert record.grade_reasons == ["영구 삭제는 되돌릴 수 없습니다."]


async def test_pending_requests_are_published_to_the_screen(db_engine: AsyncEngine) -> None:
    kit = _build(db_engine, [FakeTool("delete", PermissionGrade.REVERSIBLE)])
    seen: list[int] = []

    async def watch() -> None:
        async for event in kit.stream.subscribe(heartbeat_seconds=_WAIT_SECONDS):
            if event is not None and event.name == EVENT_APPROVALS:
                assert isinstance(event.payload, PendingApprovals)
                seen.append(len(event.payload.items))
                if seen[-2:] == [1, 0]:
                    return

    watcher = asyncio.create_task(watch())
    await asyncio.sleep(0)
    with _in_turn(kit):
        pending_call = asyncio.create_task(kit.call("delete"))
        request = await kit.wait_for_pending()
        await asyncio.sleep(0.05)
        await kit.approvals.decide(request.id, is_approved=False, via=DecisionChannel.SCREEN)
        await pending_call
    async with asyncio.timeout(_WAIT_SECONDS):
        await watcher

    # 처음에는 기다리는 요청이 없고, 요청이 생겼다가, 대답하면 다시 없어집니다.
    assert seen == [0, 1, 0]


async def test_shutdown_closes_waiting_requests_without_running(db_engine: AsyncEngine) -> None:
    tool = FakeTool("delete", PermissionGrade.REVERSIBLE)
    kit = _build(db_engine, [tool])

    with _in_turn(kit):
        pending_call = asyncio.create_task(kit.call("delete"))
        request = await kit.wait_for_pending()
        await kit.approvals.aclose()
        result = await pending_call

    assert result.is_error
    assert tool.calls == []
    resolved = await kit.approvals.list_resolved(limit=100)
    stored = next(item for item in resolved.items if item.id == request.id)
    assert stored.status is ApprovalStatus.CANCELLED


# ── 외부 내용 ─────────────────────────────────────────────


async def test_external_content_is_untrusted_and_raises_later_light_changes(
    db_engine: AsyncEngine,
) -> None:
    reader = FakeTool("read_page", PermissionGrade.READ, result="본문", reads_external=True)
    saver = FakeTool("save", PermissionGrade.LIGHT)
    kit = _build(db_engine, [reader, saver])

    with _in_turn(kit):
        # 읽기 전의 가벼운 변경은 바로 수행합니다.
        before = await kit.call("save")
        page = await kit.call("read_page")
        after_call = asyncio.create_task(kit.call("save"))
        request = await kit.wait_for_pending()
        assert len(saver.calls) == 1
        await kit.approvals.decide(request.id, is_approved=True, via=DecisionChannel.SCREEN)
        after = await after_call

    assert not before.is_error
    assert (page.source, page.trust) == (Source.EXTERNAL, Trust.UNTRUSTED)
    assert not after.is_error
    assert request.grade == 2
    assert request.grade_reason == EXTERNAL_CONTENT_REASON
    assert len(saver.calls) == 2

    # 다음 턴은 외부 내용을 읽지 않은 상태에서 다시 시작합니다.
    kit.turn_id = f"turn-{uuid.uuid4().hex}"
    with _in_turn(kit):
        fresh = await kit.call("save")
    assert not fresh.is_error
    assert kit.approvals.pending == ()


async def test_mcp_tool_results_are_untrusted(db_engine: AsyncEngine) -> None:
    tool = FakeTool("mcp_lookup", PermissionGrade.READ, location=ExecutionLocation.MCP)
    kit = _build(db_engine, [tool])

    with _in_turn(kit):
        result = await kit.call("mcp_lookup")

    assert (result.source, result.trust) == (Source.MCP_TOOL, Trust.UNTRUSTED)
    [record] = await kit.records()
    assert record.location is ExecutionLocation.MCP


# ── 실행 중의 실패 ───────────────────────────────────────────


async def test_tool_error_is_returned_as_a_failed_result(db_engine: AsyncEngine) -> None:
    tool = FakeTool("open", PermissionGrade.LIGHT, failure=ToolError("그런 프로그램이 없습니다."))
    kit = _build(db_engine, [tool])

    with _in_turn(kit):
        result = await kit.call("open")

    assert (result.text, result.is_error) == ("그런 프로그램이 없습니다.", True)
    [record] = await kit.records()
    assert record.outcome is ExecutionOutcome.FAILED
    assert record.result_summary == "그런 프로그램이 없습니다."


async def test_unexpected_error_does_not_leak_details_to_the_model(
    db_engine: AsyncEngine,
) -> None:
    tool = FakeTool("open", PermissionGrade.LIGHT, failure=RuntimeError("secret-path C:\\x"))
    kit = _build(db_engine, [tool])

    with _in_turn(kit):
        result = await kit.call("open")

    assert result.is_error
    assert "secret-path" not in result.text
    [record] = await kit.records()
    assert record.outcome is ExecutionOutcome.FAILED
    assert record.result_summary is None


async def test_slow_tool_is_stopped_at_its_time_limit(db_engine: AsyncEngine) -> None:
    tool = FakeTool("slow", PermissionGrade.READ, hold=asyncio.Event(), timeout_seconds=0.05)
    kit = _build(db_engine, [tool])

    with _in_turn(kit):
        result = await kit.call("slow")

    assert result.is_error
    assert "시간 제한" in result.text
    [record] = await kit.records()
    assert record.outcome is ExecutionOutcome.TIMED_OUT


async def test_stopping_a_running_tool_is_recorded_as_cancelled(db_engine: AsyncEngine) -> None:
    tool = FakeTool("slow", PermissionGrade.READ, hold=asyncio.Event())
    kit = _build(db_engine, [tool])

    with _in_turn(kit):
        running = asyncio.create_task(kit.call("slow"))
        async with asyncio.timeout(_WAIT_SECONDS):
            await tool.started.wait()
        running.cancel()
        with pytest.raises(asyncio.CancelledError):
            await running

    [record] = await kit.records()
    assert record.outcome is ExecutionOutcome.CANCELLED
    assert record.duration_ms is not None


# ── 어디까지 했는지(AG-03) ────────────────────────────────────


async def test_progress_tells_what_was_done_failed_and_refused(db_engine: AsyncEngine) -> None:
    tools: list[Tool] = [
        FakeTool("look", PermissionGrade.READ),
        FakeTool("broken", PermissionGrade.LIGHT, failure=ToolError("창을 찾지 못했습니다.")),
        FakeTool("pay", PermissionGrade.FORBIDDEN),
    ]
    kit = _build(db_engine, tools)
    progress = TurnProgress()

    with kit.gateway.turn(kit.turn_id, conversation_id=None, request_text=None, progress=progress):
        for name in ("look", "broken", "pay", "nothing"):
            await kit.call(name)

    # 없는 도구는 무엇을 하려던 것인지 알 수 없어 보고에 넣지 않습니다.
    assert progress.report() == StopReport(
        done=("look 하기",), failed=("broken 하기",), skipped=("pay 하기",)
    )


async def test_progress_of_a_turn_stopped_while_waiting_and_while_running(
    db_engine: AsyncEngine,
) -> None:
    slow = FakeTool("slow", PermissionGrade.READ, hold=asyncio.Event())
    kit = _build(db_engine, [slow, FakeTool("delete", PermissionGrade.REVERSIBLE)])
    progress = TurnProgress()

    with kit.gateway.turn(kit.turn_id, conversation_id=None, request_text=None, progress=progress):
        running = asyncio.create_task(kit.call("slow"))
        async with asyncio.timeout(_WAIT_SECONDS):
            await slow.started.wait()
        waiting = asyncio.create_task(kit.call("delete"))
        await kit.wait_for_pending()

        # 멈추기 전에 물어도, 수행 중인 일과 기다리는 일을 가려 알려 줍니다.
        expected = StopReport(unfinished=("slow 하기",), skipped=("delete 하기",))
        assert progress.report() == expected
        for task in (running, waiting):
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task

    assert progress.report() == expected
    assert [step.state for step in progress.steps] == [StepState.UNFINISHED, StepState.SKIPPED]


# ── 기록과 결과의 모양 ────────────────────────────────────────


async def test_secrets_are_masked_in_records_but_reach_the_tool(db_engine: AsyncEngine) -> None:
    tool = FakeTool("type_text", PermissionGrade.LIGHT, secret_fields=frozenset({"text"}))
    kit = _build(db_engine, [tool])

    with _in_turn(kit):
        await kit.call("type_text", {"text": "붙여 넣을 글", "password": "hunter2", "window": "a"})

    assert tool.calls == [{"text": "붙여 넣을 글", "password": "hunter2", "window": "a"}]
    [record] = await kit.records()
    assert record.arguments == {"text": MASK, "password": MASK, "window": "a"}


async def test_long_results_are_cut_for_the_model(db_engine: AsyncEngine) -> None:
    tool = FakeTool("dump", PermissionGrade.READ, result="가" * 1000)
    settings = ToolGatewaySettings(result_max_characters=200, _env_file=None)
    kit = _build(db_engine, [tool], settings=settings)

    with _in_turn(kit):
        result = await kit.call("dump")

    assert result.text.startswith("가" * 200)
    assert "여기까지만" in result.text
    assert len(result.text) < 300


async def test_activity_list_filters(db_engine: AsyncEngine) -> None:
    tools: list[Tool] = [
        FakeTool("look", PermissionGrade.READ),
        FakeTool("pay", PermissionGrade.FORBIDDEN),
        FakeTool("delete", PermissionGrade.IRREVERSIBLE),
    ]
    kit = _build(db_engine, tools, approval_wait_seconds=0.05)
    with _in_turn(kit):
        await kit.call("look", {"target": "다운로드 폴더"})
        await kit.call("pay")
        await kit.call("delete")

    async def names(query: ActivityQuery) -> list[str]:
        found = await kit.activities.list_activities(query, limit=200, offset=0)
        return [item.tool_name for item in found.items if item.request_text == kit.turn_id]

    text: Callable[..., ActivityQuery] = ActivityQuery
    assert await names(text(text=kit.turn_id)) == ["delete", "pay", "look"]
    assert await names(text(text=kit.turn_id, outcomes=[ExecutionOutcome.REFUSED])) == ["pay"]
    assert await names(text(text=kit.turn_id, grades=[PermissionGrade.IRREVERSIBLE])) == ["delete"]
    assert await names(text(text=kit.turn_id, approval_statuses=[ApprovalStatus.TIMED_OUT])) == [
        "delete"
    ]
    assert await names(text(text="다운로드 폴더")) == ["look"]
    assert await names(text(text="100%_없는 글")) == []

    page = await kit.activities.list_activities(text(text=kit.turn_id), limit=2, offset=1)
    assert page.total == 3
    assert [item.tool_name for item in page.items] == ["pay", "look"]


# ── 조작 중인 창의 표시 (UI-16) ─────────────────────────────


async def _operating_now(stream: StatusStreamService) -> OperatingStatus:
    """상태 스트림에 남아 있는, 조작 중인 창의 지금 값을 읽습니다."""
    events = stream.subscribe(heartbeat_seconds=_WAIT_SECONDS)
    try:
        async for event in events:
            if event is not None and event.name == EVENT_OPERATING:
                assert isinstance(event.payload, OperatingStatus)
                return event.payload
    finally:
        await events.aclose()
    raise AssertionError("조작 중인 창의 값이 스트림에 없습니다")


async def test_window_a_tool_worked_on_is_shown_on_screen(db_engine: AsyncEngine) -> None:
    rect = ScreenRect(left=960, top=0, width=960, height=1040)
    tool = FakeTool(
        "arrange",
        PermissionGrade.LIGHT,
        operated=OperatedWindow(name="WINWORD.EXE", rect=rect),
    )
    kit = _build(db_engine, [tool])
    before = await _operating_now(kit.stream)

    with _in_turn(kit):
        await kit.call("arrange")
    after = await _operating_now(kit.stream)

    assert before.window is None
    assert after.window is not None
    assert after.window.name == "WINWORD.EXE"
    assert (after.window.left, after.window.top) == (960, 0)
    assert (after.window.width, after.window.height) == (960, 1040)


async def test_tools_that_touch_no_window_show_nothing(db_engine: AsyncEngine) -> None:
    kit = _build(db_engine, [FakeTool("look", PermissionGrade.READ)])

    with _in_turn(kit):
        await kit.call("look")

    assert (await _operating_now(kit.stream)).window is None


async def test_a_refused_tool_shows_nothing(db_engine: AsyncEngine) -> None:
    # 거부돼 실행하지 않은 도구는 창을 다루지 않았으므로 표시하지 않습니다.
    rect = ScreenRect(left=0, top=0, width=800, height=600)
    tool = FakeTool(
        "pay", PermissionGrade.FORBIDDEN, operated=OperatedWindow(name="chrome.exe", rect=rect)
    )
    kit = _build(db_engine, [tool])

    with _in_turn(kit):
        await kit.call("pay")

    assert (await _operating_now(kit.stream)).window is None


# ── 민감한 도구 (TR-13) ───────────────────────────────────────


async def test_results_of_sensitive_tools_carry_the_mark(db_engine: AsyncEngine) -> None:
    clipboard = FakeTool("read_clip", PermissionGrade.READ, result="복사한 글", sensitive=True)
    clock = FakeTool("clock", PermissionGrade.READ)
    kit = _build(db_engine, [clipboard, clock])

    with _in_turn(kit):
        private = await kit.call("read_clip")
        plain = await kit.call("clock")

    # 모델에는 결과를 그대로 돌려주고, 학습 데이터로 모을 때 빼라는 표시만 붙입니다.
    assert (private.text, private.sensitive) == ("복사한 글", True)
    assert plain.sensitive is False


async def test_results_of_page_operations_say_so(db_engine: AsyncEngine) -> None:
    clicker = FakeTool("click", PermissionGrade.READ, group=ToolGroup.BROWSER)
    clock = FakeTool("clock", PermissionGrade.READ)
    kit = _build(db_engine, [clicker, clock])

    with _in_turn(kit):
        clicked = await kit.call("click")
        plain = await kit.call("clock")

    # 웹 페이지나 화면을 다룬 결과만 표시해, 턴 실행기가 다음 단계도 같은 도구로 잇게 합니다.
    assert clicked.operates_page is True
    assert plain.operates_page is False


class _AnsweringTool(FakeTool):
    """멈춘 화면 조작처럼 사용자에게 할 답을 정해 주는 시험용 도구."""

    async def run(self, arguments: dict[str, Any], context: ToolContext) -> ToolOutput:
        return ToolOutput(text="멈춤", is_error=True, final_answer="화면 조작을 멈췄습니다.")


async def test_an_answer_set_by_the_tool_reaches_the_turn_runner(db_engine: AsyncEngine) -> None:
    kit = _build(
        db_engine,
        [_AnsweringTool("operate", PermissionGrade.READ), FakeTool("clock", PermissionGrade.READ)],
    )

    with _in_turn(kit):
        stopped = await kit.call("operate")
        plain = await kit.call("clock")

    assert (stopped.text, stopped.final_answer) == ("멈춤", "화면 조작을 멈췄습니다.")
    assert plain.final_answer is None


# ── 사용자가 한 말과 맞지 않는 호출 ─────────────────────────────


class _PickyTool(FakeTool):
    """사용자가 한 말에 "PC"가 없으면 맞지 않는다고 하는 시험용 도구."""

    def mismatch(self, arguments: dict[str, Any], request_text: str) -> str | None:
        return None if "PC" in request_text else "PC를 다루지 않았습니다."


class _AfterOpenTool(FakeTool):
    """이번 턴에 "open"이 성공한 뒤에만 차례가 맞다고 하는 시험용 도구."""

    def out_of_order(
        self, arguments: dict[str, Any], request_text: str, succeeded: frozenset[str]
    ) -> str | None:
        return None if "open" in succeeded else "먼저 여세요."


async def test_call_made_too_early_is_sent_back_until_its_step_is_done(
    db_engine: AsyncEngine,
) -> None:
    opener = FakeTool("open", PermissionGrade.READ, result="열었습니다.")
    writer = _AfterOpenTool("write", PermissionGrade.READ, result="적었습니다.")
    kit = _build(db_engine, [opener, writer])

    with _in_turn(kit):
        early = await kit.call("write", {})
        await kit.call("open", {})
        late = await kit.call("write", {})

    # 이른 호출은 실행하지 않고 까닭을 돌려주며, 앞 단계가 성공한 뒤에는 실행합니다.
    assert (early.text, early.is_error) == ("먼저 여세요.", True)
    assert (late.text, late.is_error) == ("적었습니다.", False)
    assert len(writer.calls) == 1


class _FittingTool(FakeTool):
    """사용자의 말(턴 번호)을 인자 "said"에 채우는 시험용 도구."""

    def fit_to_request(self, arguments: dict[str, Any], request_text: str) -> dict[str, Any]:
        return {**arguments, "said": request_text}


async def test_arguments_are_fitted_to_what_the_user_said_before_running(
    db_engine: AsyncEngine,
) -> None:
    tool = _FittingTool("write", PermissionGrade.READ, result="적었습니다.")
    kit = _build(db_engine, [tool])

    with _in_turn(kit):
        result = await kit.call("write", {"text": "가"})

    # 채운 인자로 실행하고, 기록에도 채운 인자를 남기며, 턴 실행기에도 실행한 인자를 알립니다.
    assert tool.calls == [{"text": "가", "said": kit.turn_id}]
    assert result.arguments == {"text": "가", "said": kit.turn_id}
    [record] = await kit.records()
    assert record.arguments == {"text": "가", "said": kit.turn_id}


async def test_mismatched_call_is_sent_back_without_asking(db_engine: AsyncEngine) -> None:
    tool = _PickyTool("power", PermissionGrade.REVERSIBLE, result="껐습니다.")
    kit = _build(db_engine, [tool])

    with _in_turn(kit):
        result = await kit.call("power", {})

    # 승인 창을 띄우지 않고, 실행하지 않고, 모델에 까닭을 돌려줍니다.
    assert (result.text, result.is_error) == ("PC를 다루지 않았습니다.", True)
    assert tool.calls == []
    assert kit.approvals.pending == ()
    [record] = await kit.records()
    assert record.outcome is ExecutionOutcome.INVALID
