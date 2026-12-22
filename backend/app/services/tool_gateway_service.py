"""
@file tool_gateway_service.py
@description service 계층(SVC-TOOL-04) — 모델이 요청한 도구 호출을 검증, 등급 판정, 승인, 실행, 기록의 순서로 처리합니다.
@module backend.app.services.tool_gateway_service

턴 실행기가 도구를 부르는 길은 이 게이트웨이 하나뿐입니다. 모델의 출력만으로는 아무것도 실행되지 않고,
2·3등급 동작은 사용자의 승인 없이 수행하는 길이 없습니다. 모든 호출은 활동 기록에 남습니다.
"""

import asyncio
import logging
import time
import uuid
from collections.abc import Callable, Iterator, Sequence
from contextlib import AbstractContextManager, contextmanager, nullcontext
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from typing import Any, Protocol

from sqlalchemy.exc import SQLAlchemyError

from backend.app.schemas.approvals import ApprovalView
from backend.app.services.activity_service import ActivityRecord, ActivityService
from backend.app.services.approval_service import ApprovalDraft, ApprovalResult, ApprovalService
from backend.app.services.operating_mark_service import OperatingMarkService
from backend.app.services.tool_arguments import mask_secrets, validate_arguments
from backend.app.services.tool_grading import GradeDecision, decide_grade, refusal_reason
from backend.app.services.tool_registry import ToolRegistry
from backend.app.services.turn_progress import TurnProgress, TurnStep
from backend.app.services.voice_session_service import VoiceSessionService
from backend.app.tools.base import (
    ActionSummary,
    Tool,
    ToolContext,
    ToolError,
    ToolOutput,
    ToolSpec,
)
from harness.engines.ports import ToolDefinition
from harness.loop.modes import ExecutionMode
from harness.loop.tools import ToolResult
from harness.messages import Source, ToolCall, Trust
from shared.config.settings import ToolGatewaySettings
from shared.domain.tools import (
    ApprovalStatus,
    ExecutionLocation,
    ExecutionOutcome,
    PermissionGrade,
    RequestChannel,
    ToolGroup,
    needs_approval,
)
from shared.domain.voice import VoiceActivity

logger = logging.getLogger(__name__)

_MILLISECONDS = 1000

# 실행 모드와 요청한 길의 짝.
_CHANNELS: dict[ExecutionMode, RequestChannel] = {
    ExecutionMode.VOICE_CHAT: RequestChannel.VOICE,
    ExecutionMode.SCREEN_CHAT: RequestChannel.SCREEN,
    ExecutionMode.TASK: RequestChannel.TASK,
    ExecutionMode.UNATTENDED: RequestChannel.UNATTENDED,
    ExecutionMode.SCREEN_CONTROL: RequestChannel.TASK,
}

# 승인 요청이 승인이 아닌 채로 끝났을 때의 실행 결과.
_UNAPPROVED_OUTCOMES: dict[ApprovalStatus, ExecutionOutcome] = {
    ApprovalStatus.DENIED: ExecutionOutcome.DENIED,
    ApprovalStatus.TIMED_OUT: ExecutionOutcome.APPROVAL_TIMED_OUT,
    ApprovalStatus.CANCELLED: ExecutionOutcome.CANCELLED,
}

# 모델에 돌려주는 글. 모델이 사용자에게 무엇을 말해야 하는지까지 적습니다(AG-04).
_UNKNOWN_TOOL = "'{name}' 도구는 없습니다. 알려 준 도구만 부를 수 있습니다."
_INVALID_ARGUMENTS = "인자의 형식이 맞지 않아 실행하지 않았습니다. 고쳐서 다시 부르세요."
_REFUSED = (
    "수행하지 않았습니다. 까닭: {reason} 다시 시도하지 말고, 할 수 없는 까닭을 사용자에게 알리세요."
)
_UNAPPROVED_TEXTS: dict[ApprovalStatus, str] = {
    ApprovalStatus.DENIED: (
        "사용자가 승인 창에서 거부해서 수행하지 않았습니다. 다시 시도하지 말고, 승인이 필요하다거나 "
        "다시 요청하라고 하지 말고, 거부하셔서 하지 않았다고만 알리세요."
    ),
    ApprovalStatus.TIMED_OUT: (
        "승인을 물었지만 대답이 없어 취소했습니다. 수행하지 않았다고 알리세요."
    ),
    ApprovalStatus.CANCELLED: "승인을 받기 전에 취소되어 수행하지 않았습니다.",
}
# 승인을 받지 못했을 때 사용자에게 그대로 하는 답. 이 답으로 턴을 끝내 다시 묻거나 다시 부르지 않게 합니다.
_UNAPPROVED_ANSWERS: dict[ApprovalStatus, str] = {
    ApprovalStatus.DENIED: "거부하셔서 하지 않았습니다.",
    ApprovalStatus.TIMED_OUT: "승인 대답이 없어 하지 않았습니다. 필요하시면 다시 말씀해 주십시오.",
}
_INTERRUPTED = "수행하기 전에 사용자가 끼어들어 수행하지 않았습니다."
_EXECUTION_TIMED_OUT = "시간 제한({seconds:g}초)을 넘겨 그만뒀습니다. 끝났는지는 알 수 없습니다."
_EXECUTION_CRASHED = "도구를 실행하다 예상하지 못한 오류가 났습니다."
_TRUNCATED = "\n…(결과가 길어 여기까지만 전합니다)"


class ActionDialog(Protocol):
    """
    도구를 수행하기 전에 사용자와 말을 주고받는 쪽의 약속. 음성 턴이 넘깁니다.

    음성 명령은 먼저 음성으로 답한 뒤에 수행하고(VR-21), 2·3등급은 말로 묻고 음성 대답으로
    승인을 받습니다(VR-08). 대답은 이 약속을 거치지 않고 승인 서비스로 바로 들어갑니다.
    """

    async def ask(self, approval: ApprovalView) -> None:
        """
        승인을 말로 묻기 시작합니다. 대답을 기다리지 않고 돌아옵니다.

        @param approval: 대답을 기다리는 요청
        """
        ...

    def dismiss(self) -> None:
        """승인을 묻던 일을 거둡니다. 대답을 받았거나, 시간이 다 됐거나, 턴이 멈췄을 때 불립니다."""
        ...

    async def before_action(self, grade: PermissionGrade, *, is_approved: bool) -> bool:
        """
        수행하기 직전에 불립니다. 먼저 할 말을 다 들려줄 때까지 기다립니다.

        @param grade: 판정한 등급
        @param is_approved: 방금 승인을 받은 동작인지
        @returns: 수행해도 되면 True. 사용자가 끼어들어 다 들려주지 못했으면 False
        """
        ...

    def still_working(self, title: str) -> None:
        """
        수행이 길어질 때 불립니다. 아직 하는 중이라고 알립니다(AG-02).

        @param title: 하고 있는 일의 이름
        """
        ...


@dataclass
class _TurnState:
    """
    턴 하나가 도는 동안 게이트웨이가 기억하는 것.

    @param conversation_id: 대화의 번호
    @param request_text: 사용자가 한 말
    @param dialog: 수행하기 전에 사용자와 말을 주고받는 쪽. 음성 턴에만 있습니다.
    @param progress: 이 턴이 도구로 어디까지 했는지. 턴이 멈추면 부른 쪽이 읽습니다(AG-03).
    @param has_external_content: 이 턴에서 외부 내용을 읽었는지
    @param unattended_grade: 무인 실행에서 써도 되는 가장 높은 등급. 예약에 허락해 둔 값입니다(SC-04).
    @param refused: 거부한 호출의 이름을 적어 둘 곳. 무인 수행이 끝난 뒤 결과를 가리는 데 씁니다.
    """

    conversation_id: uuid.UUID | None = None
    request_text: str | None = None
    dialog: ActionDialog | None = None
    progress: TurnProgress = field(default_factory=TurnProgress)
    has_external_content: bool = False
    unattended_grade: PermissionGrade = PermissionGrade.READ
    refused: list[str] = field(default_factory=list)
    # 이번 턴에 성공한 도구의 이름. 도구가 시킨 차례를 따지는 데 씁니다(`Tool.out_of_order`).
    succeeded: set[str] = field(default_factory=set)


@dataclass
class _Attempt:
    """호출 하나를 처리하며 쌓는 값. 끝나면 활동 기록으로 남깁니다."""

    turn_id: str
    channel: RequestChannel
    state: _TurnState
    call: ToolCall
    title: str
    location: ExecutionLocation = ExecutionLocation.BACKEND
    arguments: dict[str, Any] = field(default_factory=dict)
    summary: ActionSummary | None = None
    decision: GradeDecision | None = None
    approval: ApprovalResult | None = None
    # 턴의 진행에 적어 둔 이 호출의 단계. 무엇을 할지 알기 전에는 None
    step: TurnStep | None = None
    outcome: ExecutionOutcome = ExecutionOutcome.CANCELLED
    result_summary: str | None = None
    duration_ms: int | None = None
    # normalize·fit_to_request로 인자를 바로잡았는지. 바로잡았으면 실행한 인자를 턴 실행기에 알려 줍니다.
    fitted: bool = False


class ToolGatewayService:
    """
    도구 게이트웨이. 하네스의 도구 제공자 약속(`ToolProvider`)을 따릅니다.

    @param registry: 도구 등록부
    @param approvals: 승인 서비스
    @param activities: 활동 기록 서비스
    @param settings: 실행 시간 제한과 결과 길이의 한도
    @param voice: 음성 세션. 넘기면 도구가 도는 동안 화면의 마크에 수행 중으로 보입니다.
    @param operating: 조작 중인 창의 표시. 넘기면 도구가 다룬 창을 화면에 알립니다(UI-16).
    @param now: 지금 시각(UTC)을 주는 함수
    @param clock: 흐른 시간을 재는 시계(초)
    """

    def __init__(
        self,
        *,
        registry: ToolRegistry,
        approvals: ApprovalService,
        activities: ActivityService,
        settings: ToolGatewaySettings,
        voice: VoiceSessionService | None = None,
        operating: OperatingMarkService | None = None,
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._registry = registry
        self._approvals = approvals
        self._activities = activities
        self._settings = settings
        self._voice = voice
        self._operating = operating
        self._now = now
        self._clock = clock
        self._turns: dict[str, _TurnState] = {}

    # ── 턴과의 연결 ────────────────────────────────────────────

    @contextmanager
    def turn(
        self,
        turn_id: str,
        *,
        conversation_id: uuid.UUID | None,
        request_text: str | None,
        dialog: ActionDialog | None = None,
        progress: TurnProgress | None = None,
        unattended_grade: PermissionGrade = PermissionGrade.READ,
        refused: list[str] | None = None,
    ) -> Iterator[None]:
        """
        턴 하나가 도는 동안을 감쌉니다. 감싼 동안의 도구 호출에 대화와 사용자의 말을 이어 붙입니다.

        @param turn_id: 턴의 번호
        @param conversation_id: 대화의 번호
        @param request_text: 사용자가 한 말. 승인 요청과 활동 기록에 남깁니다.
        @param dialog: 수행하기 전에 사용자와 말을 주고받는 쪽. 음성 턴이 넘깁니다.
        @param progress: 어디까지 했는지 적어 둘 곳. 넘기면 턴이 멈춘 뒤에도 부른 쪽이 읽을 수 있습니다.
        @param unattended_grade: 무인 실행에서 써도 되는 가장 높은 등급. 사람이 있는 턴에서는 쓰지 않습니다.
        @param refused: 넘기면 거부한 호출의 이름을 여기에 적습니다. 턴이 끝난 뒤 부른 쪽이 읽습니다.
        """
        self._turns[turn_id] = _TurnState(
            conversation_id=conversation_id,
            request_text=request_text,
            dialog=dialog,
            progress=progress if progress is not None else TurnProgress(),
            unattended_grade=unattended_grade,
            refused=refused if refused is not None else [],
        )
        try:
            yield
        finally:
            self._turns.pop(turn_id, None)

    def title_of(self, name: str) -> str:
        """
        도구의 화면에 보이는 이름을 내줍니다.

        @param name: 도구 이름
        @returns: 화면에 보이는 이름. 없는 도구면 받은 이름 그대로
        """
        tool = self._registry.get(name)
        return tool.spec.title if tool is not None else name

    # ── 도구 제공자의 약속 ─────────────────────────────────────────

    async def list_tools(self, mode: ExecutionMode, *, turn_id: str) -> Sequence[ToolDefinition]:
        """이 턴에서 모델에 알려 줄 도구를 등록한 순서대로 내줍니다."""
        if mode is not ExecutionMode.UNATTENDED:
            return self._registry.definitions()
        # 무인 실행: 예약에 허락해 둔 등급 안에서 써도 되는 도구만 알려 줍니다.
        state = self._turns.get(turn_id) or _TurnState()
        return self._registry.definitions(unattended_grade=state.unattended_grade)

    async def execute(self, call: ToolCall, *, turn_id: str, mode: ExecutionMode) -> ToolResult:
        """
        도구 호출 하나를 처리합니다. 실패와 거부는 예외가 아니라 `is_error`인 결과로 돌려줍니다.

        @param call: 모델이 요청한 도구 호출
        @param turn_id: 턴의 번호
        @param mode: 실행 모드
        """
        # `turn`으로 감싸지 않은 턴(작업자가 부르는 경우)은 대화와 이어지지 않은 채로 처리합니다.
        state = self._turns.get(turn_id) or _TurnState()
        attempt = _Attempt(
            turn_id=turn_id,
            channel=_CHANNELS[mode],
            state=state,
            call=call,
            title=call.name,
            arguments=mask_secrets(call.arguments, frozenset()),
        )
        try:
            return await self._process(attempt)
        finally:
            # 취소되어 나갈 때도 어디까지 했는지 적고, 기록을 남깁니다.
            if attempt.step is not None:
                attempt.step.close(attempt.outcome)
            await asyncio.shield(self._record(attempt))

    # ── 처리 단계 ─────────────────────────────────────────────

    async def _process(self, attempt: _Attempt) -> ToolResult:
        """검증, 등급 판정, 승인, 실행의 순서로 호출 하나를 처리합니다."""
        call = attempt.call

        # 1. 등록된 도구인지 확인합니다.
        tool = self._registry.get(call.name)
        if tool is None:
            attempt.outcome = ExecutionOutcome.INVALID
            return _error(_UNKNOWN_TOOL.format(name=call.name))
        spec = tool.spec
        attempt.title = spec.title
        attempt.location = spec.location
        # 뜻이 분명한 잘못 적은 인자는 검증 전에 바로잡습니다(예: 모니터 번호 칸의 "second").
        normalized = tool.normalize(call.arguments)
        if attempt.state.request_text:
            normalized = tool.fit_to_request(normalized, attempt.state.request_text)
        if normalized != call.arguments:
            call = call.model_copy(update={"arguments": normalized})
            attempt.call = call
            attempt.fitted = True
        attempt.arguments = mask_secrets(call.arguments, spec.secret_fields)

        # 2. 형식 검증: 틀리면 실행하지 않고 무엇이 틀렸는지 모델에 알립니다.
        problems = validate_arguments(spec.parameters, call.arguments)
        if problems:
            attempt.outcome = ExecutionOutcome.INVALID
            attempt.result_summary = problems[0]
            lines = "\n".join(f"- {problem}" for problem in problems)
            return _error(f"{_INVALID_ARGUMENTS}\n{lines}")

        # 사용자가 한 말과 맞지 않는 호출은 승인을 묻지 않고 모델에 돌려보냅니다.
        request_text = attempt.state.request_text
        mismatch = tool.mismatch(call.arguments, request_text) if request_text else None
        if mismatch is None and request_text:
            mismatch = tool.out_of_order(
                call.arguments, request_text, frozenset(attempt.state.succeeded)
            )
        if mismatch is not None:
            attempt.outcome = ExecutionOutcome.INVALID
            attempt.result_summary = mismatch
            return _error(mismatch)

        # 3. 등급 판정: 기본 등급에서 인자와 상황에 따라 올리기만 합니다.
        decision = decide_grade(
            tool, call.arguments, after_external_content=attempt.state.has_external_content
        )
        attempt.decision = decision
        if decision.masked_fields:
            # 밖으로 나가려던 비밀 값은 활동 기록에도 남기지 않습니다. 대상을 적는 요약도 만들지 않습니다.
            attempt.arguments = mask_secrets(
                call.arguments, spec.secret_fields | decision.masked_fields
            )
            summary = ActionSummary(title=spec.title)
        else:
            try:
                summary = await tool.summarize(call.arguments)
            except ToolError as error:
                # 대상이 없어 무엇을 할지 말할 수 없으면 수행하지 않습니다.
                attempt.outcome = ExecutionOutcome.FAILED
                attempt.result_summary = str(error)
                return _error(str(error))
        attempt.summary = summary
        attempt.title = summary.title
        attempt.step = attempt.state.progress.begin(summary.title)

        # 4. 거부: 금지된 동작과 이 실행 모드에서 할 수 없는 동작은 묻지 않고 거부합니다.
        reason = refusal_reason(
            tool,
            decision,
            attempt.channel,
            unattended_grade=attempt.state.unattended_grade,
            after_external_content=attempt.state.has_external_content,
        )
        if reason is not None:
            attempt.outcome = ExecutionOutcome.REFUSED
            attempt.result_summary = reason
            attempt.state.refused.append(summary.title)
            # 무인 실행은 하나라도 거부되면 남은 일을 하지 않고 멈춥니다. 승인받은 범위를 넘었기 때문입니다.
            is_unattended = attempt.channel is RequestChannel.UNATTENDED
            return ToolResult(
                text=_REFUSED.format(reason=reason), is_error=True, ends_turn=is_unattended
            )

        # 5. 승인: 2·3등급은 사용자의 대답을 받은 뒤에만 수행합니다.
        if needs_approval(decision.grade):
            draft = ApprovalDraft(
                turn_id=attempt.turn_id,
                conversation_id=attempt.state.conversation_id,
                tool_name=spec.name,
                summary=summary,
                grade=decision.grade,
                grade_reason=decision.reasons[-1] if decision.reasons else None,
                channel=attempt.channel,
                request_text=attempt.state.request_text,
            )
            approval = await self._wait_for_approval(attempt, draft)
            if not approval.is_approved:
                attempt.outcome = _UNAPPROVED_OUTCOMES[approval.status]
                # 거부했거나 대답이 없었으면 정해 둔 말로 턴을 끝냅니다. 모델에 맡기면 작은 모델이 같은 도구를
                # 다시 부르거나 "지울까요?" 하고 글로 다시 물었습니다.
                return ToolResult(
                    text=_UNAPPROVED_TEXTS[approval.status],
                    is_error=True,
                    final_answer=_UNAPPROVED_ANSWERS.get(approval.status),
                )

        # 6. 음성 턴은 먼저 말로 답하고, 그 말을 다 들려준 뒤에 수행합니다(VR-21).
        dialog = attempt.state.dialog
        if dialog is not None:
            is_approved = needs_approval(decision.grade)
            if not await dialog.before_action(decision.grade, is_approved=is_approved):
                attempt.outcome = ExecutionOutcome.CANCELLED
                return _error(_INTERRUPTED)

        # 7. 실행: 시간 제한 안에서 돌리고, 걸린 시간을 잽니다.
        output = await self._run(tool, attempt)
        # 실패했어도 다시 읽은 페이지를 담았으면 외부 내용을 읽은 것으로 봅니다.
        if spec.reads_external and (not output.is_error or output.shows_page):
            attempt.state.has_external_content = True
        # 찾아본 웹 자료는 답 아래에 출처로 보이도록 턴에 적어 둡니다.
        if output.sources and not output.is_error:
            attempt.state.progress.cite(output.sources)
        result = self._result(tool, output)
        # 바로잡은 인자로 실행했으면 그 인자를 알려, 모델의 호출 기록이 실제와 같게 합니다.
        # 비밀 값을 담는 도구는 기록에 다시 쓰지 않습니다.
        if attempt.fitted and not spec.secret_fields:
            result = replace(result, arguments=dict(attempt.call.arguments))
        return result

    async def _wait_for_approval(self, attempt: _Attempt, draft: ApprovalDraft) -> ApprovalResult:
        """승인을 묻고 대답을 기다립니다. 기다리다 턴이 멈춰도 요청이 어떻게 끝났는지 기록에 남깁니다."""
        request = await self._approvals.open(draft)
        dialog = attempt.state.dialog
        try:
            # 음성 턴이면 말로도 묻습니다. 대답은 음성으로도 화면으로도 올 수 있습니다.
            if dialog is not None:
                await dialog.ask(request)
            attempt.approval = await self._approvals.wait(request.id)
        except (asyncio.CancelledError, Exception):
            # 대답을 받지 못하고 나갑니다(턴이 멈췄거나 묻다가 오류). 수행하지 않습니다.
            attempt.approval = ApprovalResult(
                approval_id=request.id, status=ApprovalStatus.CANCELLED, decided_via=None
            )
            # 말로 묻다가 나가면 아직 기다리기 전이라 요청이 열려 있습니다. 취소로 닫습니다.
            await asyncio.shield(self._approvals.cancel(request.id))
            raise
        finally:
            if dialog is not None:
                dialog.dismiss()
        return attempt.approval

    async def _run(self, tool: Tool, attempt: _Attempt) -> ToolOutput:
        """도구를 시간 제한 안에서 실행하고 결과를 냅니다. 실패는 결과로 바꿉니다."""
        spec = tool.spec
        timeout_seconds = spec.timeout_seconds or self._default_timeout(spec.location)
        context = ToolContext(
            turn_id=attempt.turn_id,
            conversation_id=attempt.state.conversation_id,
            channel=attempt.channel,
            now=self._now(),
        )

        started = self._clock()
        if attempt.step is not None:
            attempt.step.start()
        announcer = self._start_announcer(attempt)
        try:
            with self._working(attempt.title):
                async with asyncio.timeout(timeout_seconds):
                    output = await tool.run(attempt.call.arguments, context)
        except TimeoutError:
            attempt.outcome = ExecutionOutcome.TIMED_OUT
            output = ToolOutput(
                text=_EXECUTION_TIMED_OUT.format(seconds=timeout_seconds), is_error=True
            )
        except ToolError as error:
            attempt.outcome = ExecutionOutcome.FAILED
            output = ToolOutput(text=str(error), is_error=True, summary=str(error))
        except Exception:
            # 도구 안의 오류가 턴을 무너뜨리지 않게 결과로 바꿉니다. 자세한 내용은 로그에만 남깁니다.
            logger.exception("도구 게이트웨이: '%s' 도구가 오류로 끝났습니다", spec.name)
            attempt.outcome = ExecutionOutcome.FAILED
            output = ToolOutput(text=_EXECUTION_CRASHED, is_error=True)
        else:
            is_failure = output.is_error
            attempt.outcome = ExecutionOutcome.FAILED if is_failure else ExecutionOutcome.SUCCEEDED
            if not is_failure:
                attempt.state.succeeded.add(spec.name)
        finally:
            if announcer is not None:
                announcer.cancel()
            attempt.duration_ms = int((self._clock() - started) * _MILLISECONDS)

        attempt.result_summary = output.summary
        # 도구가 창을 다뤘으면 그 창을 화면에 알립니다.
        if self._operating is not None and output.operated is not None and not output.is_error:
            self._operating.show(output.operated.name, output.operated.rect)
        return output

    def _default_timeout(self, location: ExecutionLocation) -> float:
        """도구가 따로 정하지 않았을 때의 실행 시간 제한."""
        if location is ExecutionLocation.MCP:
            return self._settings.mcp_timeout_seconds
        return self._settings.builtin_timeout_seconds

    def _working(self, title: str) -> AbstractContextManager[None]:
        """음성 세션에 수행 중임과 하는 일의 이름을 알리는 구간을 만듭니다."""
        if self._voice is None:
            return nullcontext()
        return self._voice.activity(VoiceActivity.WORKING, title=title)

    def _start_announcer(self, attempt: _Attempt) -> asyncio.Task[None] | None:
        """
        음성 턴이면, 수행이 길어질 때 아직 하는 중이라고 말하는 일을 띄웁니다(AG-02).

        @returns: 띄운 일. 수행이 끝나면 부른 쪽이 그만두게 합니다. 음성 턴이 아니면 None
        """
        dialog = attempt.state.dialog
        if dialog is None:
            return None
        return asyncio.create_task(self._announce_progress(dialog, attempt.title))

    async def _announce_progress(self, dialog: ActionDialog, title: str) -> None:
        """정한 시간이 지나면 아직 하는 중이라고 말하고, 이어지면 정한 간격으로 다시 말합니다."""
        await asyncio.sleep(self._settings.progress_notice_seconds)
        while True:
            dialog.still_working(title)
            await asyncio.sleep(self._settings.progress_repeat_seconds)

    def _result(self, tool: Tool, output: ToolOutput) -> ToolResult:
        """도구의 결과를 턴 실행기에 돌려줄 모양으로 바꿉니다. 긴 결과는 잘라 냅니다."""
        text = output.text
        limit = self._settings.result_max_characters
        if len(text) > limit:
            text = f"{text[:limit]}{_TRUNCATED}"

        spec = tool.spec
        # MCP 도구와 외부에서 읽어 온 결과는 지시로 믿지 않는 자료로 넘깁니다.
        source = Source.BUILTIN_TOOL
        trust = Trust.TRUSTED
        if spec.location is ExecutionLocation.MCP:
            source, trust = Source.MCP_TOOL, Trust.UNTRUSTED
        elif spec.reads_external:
            source, trust = Source.EXTERNAL, Trust.UNTRUSTED
        return ToolResult(
            text=text,
            is_error=output.is_error,
            source=source,
            trust=trust,
            # 사적인 내용이 담길 수 있는 결과는 표시해 두어, 학습 데이터로 모을 때 뺍니다(TR-13).
            sensitive=spec.sensitive,
            is_repeatable=_is_repeatable(spec),
            operates_page=spec.group in _STATE_DEPENDENT_GROUPS,
            final_answer=output.final_answer,
        )

    async def _record(self, attempt: _Attempt) -> None:
        """호출 하나를 활동 기록으로 남깁니다. 기록에 실패해도 턴은 이어 갑니다."""
        decision = attempt.decision
        summary = attempt.summary
        approval = attempt.approval
        base_grade = decision.base if decision is not None else PermissionGrade.READ
        record = ActivityRecord(
            turn_id=attempt.turn_id,
            conversation_id=attempt.state.conversation_id,
            tool_name=attempt.call.name,
            title=attempt.title,
            target=summary.target if summary is not None else None,
            detail=summary.detail if summary is not None else None,
            arguments=attempt.arguments,
            location=attempt.location,
            base_grade=base_grade,
            grade=decision.grade if decision is not None else base_grade,
            grade_reasons=decision.reasons if decision is not None else (),
            request_channel=attempt.channel,
            request_text=attempt.state.request_text,
            outcome=attempt.outcome,
            approval_id=approval.approval_id if approval is not None else None,
            approval_status=approval.status if approval is not None else None,
            approval_channel=approval.decided_via if approval is not None else None,
            result_summary=attempt.result_summary,
            duration_ms=attempt.duration_ms,
        )
        try:
            await self._activities.record(record)
        except (SQLAlchemyError, OSError):
            logger.exception("도구 게이트웨이: 활동 기록을 남기지 못했습니다")


# 같은 인자라도 지금 화면이나 페이지에 따라 하는 일이 달라지는 도구의 묶음(요소 번호, 좌표로 다룸).
_STATE_DEPENDENT_GROUPS = frozenset({ToolGroup.BROWSER, ToolGroup.SCREEN})


def _is_repeatable(spec: ToolSpec) -> bool:
    """
    성공한 뒤에도 같은 호출을 다시 실행해도 되는 도구인지 봅니다.

    조회는 아무것도 바꾸지 않고, 화면·웹 조작은 같은 인자라도 다른 곳을 다룰 수 있어 다시 실행합니다.
    그 밖의 도구(프로그램 실행, 글 적기 따위)는 같은 턴에서 실패했을 때만 다시 실행합니다.
    """
    if spec.base_grade is PermissionGrade.READ:
        return True
    return spec.group in _STATE_DEPENDENT_GROUPS


def _error(text: str) -> ToolResult:
    """실행하지 않고 돌려주는 오류 결과를 만듭니다."""
    return ToolResult(text=text, is_error=True)
