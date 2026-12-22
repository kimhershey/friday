"""
@file unattended_turn_service.py
@description service 계층(SVC-SCHD-05) — 사람이 없는 채로 명령 하나를 모델과 도구로 수행합니다. 명령 예약이 씁니다(SC-04).
@module backend.app.services.unattended_turn_service

하네스의 무인 예약 모드로 턴 하나를 돌립니다. 승인을 받을 수 없으므로, 도구는 예약에 허락해 둔 등급까지만
씁니다(판정은 도구 게이트웨이). 대화 기록에는 남기지 않고, 답은 부른 쪽이 수행 기록에 적습니다.
"""

import uuid
from collections.abc import Awaitable, Callable
from contextlib import aclosing
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum

from backend.app.ports.chat_engines import EngineState
from backend.app.services.conversation_service import CHAT_SLOT
from backend.app.services.memory_service import MemoryService
from backend.app.services.slot_runtime_service import SlotEmptyError, SlotRuntimeService
from backend.app.services.tool_gateway_service import ToolGatewayService
from harness.context.assembler import ConversationState, TurnInput
from harness.context.memory import format_facts
from harness.context.situation import InputChannel, Situation
from harness.loop.modes import ExecutionMode
from harness.loop.trace import TurnOutcome
from harness.loop.turn_runner import TurnCompleted, TurnRequest, TurnResult, TurnRunner
from harness.messages import Source
from shared.domain.operating_mode import OPERATING_MODE_LABELS
from shared.domain.tools import PermissionGrade

# 모델에 상황을 알리는 말. 묻지 말고 할 수 있는 데까지 하게 합니다.
_EVENT = (
    '사용자가 맞춰 둔 예약 "{title}"의 시각이 되어 아래의 일을 수행합니다. '
    "사용자는 자리에 없을 수 있으니 되묻지 말고, 쓸 수 있는 도구로 할 수 있는 데까지 한 뒤 "
    "결과를 소리 내어 읽기 좋게 짧게 알려 주세요. 쓸 수 없는 도구가 필요한 일이면 하지 못한 까닭을 알려 주세요."
)


class NotReadyReason(StrEnum):
    """지금 수행할 수 없는 까닭."""

    SLOT_EMPTY = "slot_empty"  # 대화 자리에 모델이 없음
    ENGINE_LOADING = "engine_loading"  # 모델을 올리는 중
    ENGINE_DOWN = "engine_down"  # 추론 서버에 접속할 수 없음


class NotReadyError(Exception):
    """
    모델이 준비되지 않아 지금은 수행할 수 없을 때. 조금 뒤에 다시 해 볼 수 있습니다.

    @param reason: 수행할 수 없는 까닭
    """

    def __init__(self, reason: NotReadyReason) -> None:
        super().__init__(reason.value)
        self.reason = reason


@dataclass(frozen=True)
class UnattendedResult:
    """
    무인 수행의 결과.

    @param is_completed: 끝까지 했는지. 한도나 오류로 멈췄으면 False
    @param answer: 모델이 남긴 답
    @param stop_reason: 한도나 오류로 멈췄으면 그 까닭의 부호
    @param refused: 허락한 등급을 넘거나 무인으로 할 수 없어 거부한 동작의 이름
    """

    is_completed: bool
    answer: str
    stop_reason: str | None
    refused: tuple[str, ...] = ()


class UnattendedTurnService:
    """
    무인 수행 서비스.

    @param slot_runtime: 자리의 실행 구성을 내주는 서비스
    @param memory: 기억 서비스. 기억한 사실을 입력에 붙입니다.
    @param tools: 도구 게이트웨이. 없으면 도구 없이 답만 만듭니다.
    @param timezone: 사용자가 있는 곳의 시간대 이름
    @param call_name: 프라이데이가 사용자를 부르는 이름을 읽는 함수. 넘기지 않으면 이름 없이 말합니다.
    @param now: 지금 시각(UTC)을 주는 함수. 테스트에서 바꿉니다.
    """

    def __init__(
        self,
        *,
        slot_runtime: SlotRuntimeService,
        memory: MemoryService,
        tools: ToolGatewayService | None,
        timezone: str,
        call_name: Callable[[], Awaitable[str | None]] | None = None,
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._call_name = call_name
        self._slot_runtime = slot_runtime
        self._memory = memory
        self._tools = tools
        self._timezone = timezone
        self._now = now

    async def run(
        self, command: str, *, title: str, max_grade: PermissionGrade
    ) -> UnattendedResult:
        """
        명령 하나를 사람 없이 수행합니다.

        @param command: 시킬 일(사용자가 예약에 적어 둔 말)
        @param title: 예약의 이름
        @param max_grade: 묻지 않고 써도 되는 도구의 가장 높은 등급
        @returns: 끝까지 했는지와 모델이 남긴 답
        @raises NotReadyError 자리에 모델이 없거나 추론 서버가 준비되지 않았을 때
        """
        # 1) 자리의 실행 구성과 추론 서버의 상태를 확인합니다.
        try:
            runtime = await self._slot_runtime.get(CHAT_SLOT)
        except SlotEmptyError as error:
            raise NotReadyError(NotReadyReason.SLOT_EMPTY) from error
        engine_state = await self._slot_runtime.engine_state(runtime)
        if engine_state is EngineState.LOADING:
            raise NotReadyError(NotReadyReason.ENGINE_LOADING)
        if engine_state is EngineState.DOWN:
            raise NotReadyError(NotReadyReason.ENGINE_DOWN)

        # 2) 입력을 만듭니다. 지난 대화는 붙이지 않고, 기억한 사실만 붙입니다.
        now = self._now()
        user_summary = format_facts(
            await self._memory.recall_facts(),
            counter=runtime.counter,
            max_tokens=runtime.spec.context.memory_summary,
        )
        situation = Situation(
            now=now,
            timezone=self._timezone,
            # 결과는 소리 내어 읽어 주므로 말로 답하는 형식을 씁니다.
            channel=InputChannel.VOICE,
            pc_mode=OPERATING_MODE_LABELS[self._slot_runtime.operating_mode],
            user_name=await self._call_name() if self._call_name is not None else None,
        )
        turn_input = TurnInput(
            text=command,
            situation=situation,
            source=Source.VOICE,
            events=(_EVENT.format(title=title),),
        )
        turn_id = uuid.uuid4().hex
        request = TurnRequest(
            turn_id=turn_id,
            mode=ExecutionMode.UNATTENDED,
            input_message=runtime.assembler.build_input_message(
                turn_input, turn_index=0, created_at=now
            ),
            state=ConversationState(user_summary=user_summary),
        )

        # 3) 턴을 돌립니다. 도구 게이트웨이에는 허락한 등급을 알려 두고, 거부한 호출을 받아 둡니다.
        refused: list[str] = []
        result = await self._run_turn(runtime.runner, request, command, max_grade, refused)
        if result is None:
            return UnattendedResult(
                is_completed=False, answer="", stop_reason=None, refused=tuple(refused)
            )

        # 4) 거부된 동작이 있으면, 모델이 했다고 답했더라도 끝까지 한 것으로 보지 않습니다.
        is_completed = result.outcome is TurnOutcome.COMPLETED and not refused
        return UnattendedResult(
            is_completed=is_completed,
            answer=result.answer.strip(),
            stop_reason=result.stop_reason.value if result.stop_reason is not None else None,
            refused=tuple(refused),
        )

    async def _run_turn(
        self,
        runner: TurnRunner,
        request: TurnRequest,
        command: str,
        max_grade: PermissionGrade,
        refused: list[str],
    ) -> TurnResult | None:
        """
        턴을 끝까지 돌려 결과를 내줍니다. 도구 호출에는 시킨 일과 허락한 등급을 이어 붙입니다.

        @param refused: 게이트웨이가 거부한 호출의 이름을 적어 줄 곳
        """
        if self._tools is None:
            return await _collect(runner, request)
        with self._tools.turn(
            request.turn_id,
            conversation_id=None,
            request_text=command,
            unattended_grade=max_grade,
            refused=refused,
        ):
            return await _collect(runner, request)


async def _collect(runner: TurnRunner, request: TurnRequest) -> TurnResult | None:
    """턴의 사건을 끝까지 받아 마지막 결과만 내줍니다."""
    result: TurnResult | None = None
    async with aclosing(runner.run(request)) as events:
        async for event in events:
            if isinstance(event, TurnCompleted):
                result = event.result
    return result
