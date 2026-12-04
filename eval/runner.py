"""
@file runner.py
@description 평가 하네스(HRN-EVAL-01) — 평가 세트의 항목을 턴 실행기로 돌리고 점수를 모읍니다.
@module eval.runner
"""

import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime

from eval.cases import EvalCase, EvalSet
from eval.scoring import CheckFailure, score_result
from harness.context.assembler import ContextAssembler, ConversationState, TurnInput
from harness.context.situation import InputChannel, Situation
from harness.context.tokens import HeuristicTokenCounter, TokenCounter
from harness.engines.ports import ChatEngine
from harness.loop.modes import ExecutionMode
from harness.loop.tools import NullToolProvider, ToolProvider
from harness.loop.trace import InMemoryTraceSink, StopReason
from harness.loop.turn_runner import TurnCompleted, TurnRequest, TurnResult, TurnRunner
from harness.messages import Message, MessageMeta, Source, assistant_message, user_message
from harness.prompts.loader import SystemPrompt
from harness.spec import RunSpec

_CHANNEL_MODES = {
    InputChannel.VOICE: (ExecutionMode.VOICE_CHAT, Source.VOICE),
    InputChannel.SCREEN: (ExecutionMode.SCREEN_CHAT, Source.SCREEN),
}


@dataclass(frozen=True)
class CaseResult:
    """
    평가 항목 하나의 결과.

    @param failures: 어긴 규칙. 비어 있으면 통과입니다.
    @param answer: 모델의 답
    @param stop_reason: 턴이 한도나 오류로 멈췄으면 그 까닭
    """

    case_id: str
    failures: tuple[CheckFailure, ...]
    answer: str
    stop_reason: StopReason | None = None

    @property
    def passed(self) -> bool:
        """통과했는지."""
        return not self.failures


@dataclass(frozen=True)
class SetReport:
    """
    평가 세트 하나의 결과.

    @param spec_label: 돌린 실행 명세의 이름과 버전
    @param profile_id: 돌린 모델의 프로필
    """

    set_id: str
    set_version: int
    spec_label: str
    profile_id: str
    results: tuple[CaseResult, ...]

    @property
    def total(self) -> int:
        """항목 수."""
        return len(self.results)

    @property
    def passed(self) -> int:
        """통과한 항목 수."""
        return sum(1 for result in self.results if result.passed)

    @property
    def score(self) -> float:
        """통과한 비율(0~1)."""
        return self.passed / self.total if self.total else 0.0


class EvalRunner:
    """
    평가 실행기. 자리 하나(엔진, 실행 명세)에 묶여 있습니다.

    @param slot: 자리 이름
    @param engine: 추론 엔진
    @param spec: 자리별 실행 명세
    @param system_prompt: 지시문 조각을 이은 글
    @param tools: 도구 제공자. 도구 호출 세트는 모의 제공자를 넘깁니다.
    @param counter: 토큰 계산기
    @param clock: 흐른 시간을 재는 시계(초)
    """

    def __init__(
        self,
        *,
        slot: str,
        engine: ChatEngine,
        spec: RunSpec,
        system_prompt: SystemPrompt,
        tools: ToolProvider | None = None,
        counter: TokenCounter | None = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._engine = engine
        self._spec = spec
        self._assembler = ContextAssembler(
            spec=spec,
            profile=engine.profile,
            system_prompt=system_prompt,
            counter=counter if counter is not None else HeuristicTokenCounter(),
        )
        self._runner = TurnRunner(
            slot=slot,
            engine=engine,
            spec=spec,
            system_prompt=system_prompt,
            assembler=self._assembler,
            tools=tools if tools is not None else NullToolProvider(),
            trace_sink=InMemoryTraceSink(),
            clock=clock,
        )

    def _history(self, case: EvalCase) -> list[Message]:
        """평가 항목의 지난 대화를 표준 메시지로 바꿉니다."""
        messages: list[Message] = []
        for index, turn in enumerate(case.history):
            meta = MessageMeta(turn_index=index)
            messages.append(user_message(turn.user, meta=meta))
            messages.append(assistant_message(turn.assistant, meta=meta))
        return messages

    async def run_case(self, eval_set: EvalSet, case: EvalCase) -> CaseResult:
        """
        평가 항목 하나를 돌리고 채점합니다.

        @param eval_set: 항목이 든 세트(상황 정보의 시각과 시간대)
        @param case: 평가 항목
        """
        mode, source = _CHANNEL_MODES[case.channel]
        situation = Situation(now=eval_set.now, timezone=eval_set.timezone, channel=case.channel)
        turn_input = TurnInput(
            text=case.input, situation=situation, source=source, memories=case.memories
        )
        input_message = self._assembler.build_input_message(
            turn_input, turn_index=len(case.history), created_at=datetime.now(UTC)
        )
        request = TurnRequest(
            turn_id=f"eval-{eval_set.id}-{case.id}",
            mode=mode,
            input_message=input_message,
            state=ConversationState(history=self._history(case)),
        )

        # 턴을 끝까지 돌려 마지막 사건의 결과만 씁니다.
        result: TurnResult | None = None
        async for event in self._runner.run(request):
            if isinstance(event, TurnCompleted):
                result = event.result
        if result is None:
            raise RuntimeError("턴 실행기가 결과 없이 끝났습니다")

        failures = score_result(case, result)
        return CaseResult(
            case_id=case.id,
            failures=tuple(failures),
            answer=result.answer,
            stop_reason=result.stop_reason,
        )

    async def run_set(self, eval_set: EvalSet) -> SetReport:
        """
        평가 세트의 모든 항목을 차례로 돌립니다.

        @param eval_set: 평가 세트
        """
        results = [await self.run_case(eval_set, case) for case in eval_set.cases]
        return SetReport(
            set_id=eval_set.id,
            set_version=eval_set.version,
            spec_label=self._spec.label,
            profile_id=self._engine.profile.id,
            results=tuple(results),
        )
