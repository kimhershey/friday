"""
@file test_turn_runner.py
@description 턴 실행기(HRN-LOOP-01)가 답을 문장으로 내보내고, 한도와 오류와 취소를 다루는지 확인합니다.
@module harness.tests.test_turn_runner
"""

from collections.abc import Sequence
from contextlib import aclosing

from harness.context.assembler import ConversationState
from harness.engines.errors import EngineUnavailableError
from harness.engines.ports import (
    EngineEvent,
    Finished,
    FinishReason,
    ReasoningDelta,
    TextDelta,
    ToolCallDelta,
    ToolDefinition,
    Usage,
)
from harness.engines.profile import ContextLength
from harness.engines.scripted import text_script
from harness.loop.modes import ExecutionMode
from harness.loop.tools import ToolResult
from harness.loop.trace import StopReason, TurnOutcome
from harness.loop.turn_runner import (
    AnswerDelta,
    AnswerRestarted,
    ReasoningChunk,
    ToolFinished,
    ToolStarted,
    TurnCompleted,
    TurnEvent,
    TurnRequest,
    TurnResult,
    TurnStarted,
)
from harness.messages import Role, Source, ToolCall, Trust, user_message
from harness.spec import ContextBudget, LoopLimits
from harness.tests.support import FakeClock, RunnerKit, make_input, make_profile, make_spec


class _EchoTools:
    """부른 호출을 적어 두고 정한 결과를 돌려주는 도구 제공자."""

    def __init__(self, result: ToolResult | None = None) -> None:
        self.calls: list[ToolCall] = []
        self._result = result if result is not None else ToolResult(text="21:14")

    async def list_tools(self, mode: ExecutionMode, *, turn_id: str) -> Sequence[ToolDefinition]:
        return (ToolDefinition(name="clock", description="지금 시각을 알려 줍니다."),)

    async def execute(self, call: ToolCall, *, turn_id: str, mode: ExecutionMode) -> ToolResult:
        self.calls.append(call)
        return self._result


def _tool_script(name: str = "clock", arguments: str = "{}") -> list[EngineEvent]:
    """도구 호출 하나로 끝나는 대본을 만듭니다."""
    return [
        ToolCallDelta(index=0, id="call_1", name=name, arguments=arguments),
        Finished(reason=FinishReason.TOOL_CALLS),
    ]


async def _run(kit: RunnerKit, text: str, **options: object) -> tuple[list[TurnEvent], TurnResult]:
    """턴 하나를 끝까지 돌리고 사건과 결과를 내줍니다."""
    request = TurnRequest(
        turn_id="turn-1",
        mode=ExecutionMode.SCREEN_CHAT,
        input_message=make_input(kit.assembler, text),
        **options,  # type: ignore[arg-type]
    )
    events = [event async for event in kit.runner.run(request)]
    last = events[-1]
    assert isinstance(last, TurnCompleted)
    return events, last.result


async def test_answer_comes_out_sentence_by_sentence() -> None:
    kit = RunnerKit([text_script("안녕하", "세요. 무엇을 ", "도와드릴까요?")])

    events, result = await _run(kit, "안녕")

    assert isinstance(events[0], TurnStarted)
    deltas = [event.text for event in events if isinstance(event, AnswerDelta)]
    assert deltas == ["안녕하세요. ", "무엇을 도와드릴까요?"]
    assert result.outcome is TurnOutcome.COMPLETED
    assert result.answer == "안녕하세요. 무엇을 도와드릴까요?"
    assert [message.role for message in result.new_messages] == [Role.USER, Role.ASSISTANT]


async def test_trace_records_spec_tokens_and_timing() -> None:
    usage = Usage(prompt_tokens=120, completion_tokens=8, cached_tokens=100)
    script: list[EngineEvent] = [
        TextDelta("네, 알겠습니다."),
        Finished(reason=FinishReason.STOP, usage=usage),
    ]
    kit = RunnerKit([script], clock=FakeClock(step_seconds=0.01))

    _, result = await _run(kit, "확인", conversation_id="conv-1")

    trace = kit.sink.traces[0]
    assert trace == result.trace
    assert trace.spec_label == "chat_main/default@v1"
    assert trace.profile_id == "test-model"
    assert trace.conversation_id == "conv-1"
    assert trace.prompt_pieces == (("identity", "v1"),)
    assert trace.model_calls[0].prompt_tokens == 120
    assert trace.model_calls[0].cached_tokens == 100
    assert trace.model_calls[0].first_token_ms is not None
    assert trace.zone_tokens["input"] > 0
    assert trace.duration_ms > 0
    # 엔진이 알려 준 토큰 수는 답 메시지에 적어 두어 다음 조립에 씁니다.
    assert result.new_messages[-1].meta.token_count == 8


async def test_request_carries_system_history_and_input_in_order() -> None:
    kit = RunnerKit([text_script("그건 알람이에요.")])
    history = [user_message("알람 맞춰 줘"), user_message("취소")]

    await _run(kit, "그거 뭐였지?", state=ConversationState(history=history))

    sent = kit.engine.requests[0].messages
    assert [message.role for message in sent] == [Role.SYSTEM, Role.USER, Role.USER, Role.USER]
    assert sent[-1].plain_text == "그거 뭐였지?"
    assert "<situation>" in sent[-1].text
    assert kit.engine.requests[0].generation.temperature is None


async def test_reasoning_is_reported_but_kept_out_of_the_answer() -> None:
    script: list[EngineEvent] = [
        ReasoningDelta("사용자가 인사를 했다."),
        TextDelta("안녕하세요."),
        Finished(reason=FinishReason.STOP),
    ]
    kit = RunnerKit([script])

    events, result = await _run(kit, "안녕", reasoning=True)

    assert [event.text for event in events if isinstance(event, ReasoningChunk)] == [
        "사용자가 인사를 했다."
    ]
    assert result.answer == "안녕하세요."
    assert result.new_messages[-1].reasoning == "사용자가 인사를 했다."
    assert kit.engine.requests[0].reasoning is True


async def test_foreign_script_triggers_one_regeneration() -> None:
    kit = RunnerKit(
        [
            text_script("좋은 질문이에요. 그것은 重要한 문제입니다. 더 말하면"),
            text_script("좋은 질문이에요. 그것은 중요한 문제입니다."),
        ]
    )

    events, result = await _run(kit, "이게 왜 문제야?")

    kinds = [type(event) for event in events]
    assert kinds.count(AnswerRestarted) == 1
    assert result.answer == "좋은 질문이에요. 그것은 중요한 문제입니다."
    assert "重要" not in "".join(e.text for e in events if isinstance(e, AnswerDelta))
    assert result.trace.language_retries == 1
    assert result.trace.model_calls[0].discarded
    assert not result.trace.language_stripped
    # 다시 부를 때만 알림을 붙이고, 그 알림은 대화 기록에 남기지 않습니다.
    assert "한국어가 아닌 글자" in kit.engine.requests[1].messages[-1].text
    assert all("한국어가 아닌 글자" not in message.text for message in result.new_messages)


async def test_foreign_script_is_stripped_when_regeneration_also_fails() -> None:
    kit = RunnerKit([text_script("重要합니다."), text_script("중요(重要)합니다.")])

    _, result = await _run(kit, "이게 왜 문제야?")

    assert result.answer == "중요합니다."
    assert result.trace.language_stripped
    assert result.outcome is TurnOutcome.COMPLETED


async def test_translation_request_is_not_regenerated() -> None:
    kit = RunnerKit([text_script("'고맙습니다'는 일본어로 ありがとう예요.")])

    _, result = await _run(kit, "'고맙습니다'를 일본어로 번역해 줘")

    assert "ありがとう" in result.answer
    assert result.trace.language_retries == 0


async def test_tool_call_runs_and_result_goes_back_to_the_model() -> None:
    tools = _EchoTools()
    kit = RunnerKit(
        [_tool_script(arguments='{"zone": "서울"}'), text_script("지금은 21시 14분이에요.")],
        spec=make_spec(tools_bundle="core"),
        tools=tools,
    )

    events, result = await _run(kit, "지금 몇 시야?")

    assert tools.calls[0].arguments == {"zone": "서울"}
    assert [type(e) for e in events if isinstance(e, ToolStarted | ToolFinished)] == [
        ToolStarted,
        ToolFinished,
    ]
    assert [message.role for message in result.new_messages] == [
        Role.USER,
        Role.ASSISTANT,
        Role.TOOL,
        Role.ASSISTANT,
    ]
    second_request = kit.engine.requests[1].messages
    assert second_request[-1].role is Role.TOOL
    assert second_request[-1].text == "21:14"
    assert kit.engine.requests[0].tools[0].name == "clock"
    assert result.trace.tool_calls[0].name == "clock"
    assert result.answer == "지금은 21시 14분이에요."


async def test_untrusted_tool_result_keeps_its_trust_mark() -> None:
    tools = _EchoTools(ToolResult(text="웹 글", source=Source.MCP_TOOL, trust=Trust.UNTRUSTED))
    kit = RunnerKit(
        [_tool_script(), text_script("찾아봤어요.")],
        spec=make_spec(tools_bundle="core"),
        tools=tools,
    )

    _, result = await _run(kit, "찾아 줘")

    assert result.new_messages[2].trust is Trust.UNTRUSTED
    assert result.new_messages[2].source is Source.MCP_TOOL


async def test_sensitive_tool_result_keeps_its_mark_and_its_text() -> None:
    tools = _EchoTools(ToolResult(text="복사한 글", sensitive=True))
    kit = RunnerKit(
        [_tool_script(), text_script("읽었어요.")],
        spec=make_spec(tools_bundle="core"),
        tools=tools,
    )

    _, result = await _run(kit, "복사한 거 읽어 줘")

    # 모델에 넣는 글은 그대로 두고, 학습 데이터로 모을 때 빼라는 표시만 남깁니다(TR-13).
    assert result.new_messages[2].meta.sensitive is True
    assert result.new_messages[2].plain_text == "복사한 글"
    assert result.new_messages[1].meta.sensitive is False


async def test_tools_are_not_offered_when_spec_has_no_bundle() -> None:
    kit = RunnerKit([text_script("네.")], tools=_EchoTools())

    await _run(kit, "안녕")

    assert kit.engine.requests[0].tools == ()


async def test_model_call_limit_stops_the_turn() -> None:
    limits = LoopLimits(chat_model_calls=2, same_call_repeats=10)
    scripts = [_tool_script(arguments=f'{{"n": {index}}}') for index in range(2)]
    kit = RunnerKit(scripts, spec=make_spec(limits=limits, tools_bundle="core"), tools=_EchoTools())

    _, result = await _run(kit, "계속 확인해")

    assert result.outcome is TurnOutcome.LIMIT_REACHED
    assert result.stop_reason is StopReason.MODEL_CALL_LIMIT
    assert len(kit.engine.requests) == 2


async def test_same_tool_call_repeated_stops_the_turn() -> None:
    limits = LoopLimits(same_call_repeats=2)
    tools = _EchoTools()
    kit = RunnerKit(
        [_tool_script() for _ in range(3)],
        spec=make_spec(limits=limits, tools_bundle="core"),
        tools=tools,
    )

    _, result = await _run(kit, "몇 시야?")

    assert result.stop_reason is StopReason.REPEATED_TOOL_CALL
    assert len(tools.calls) == 2


async def test_broken_tool_call_is_retried_once_then_reported() -> None:
    broken: list[EngineEvent] = [
        ToolCallDelta(index=0, id="call_1", name="clock", arguments='{"zone": '),
        Finished(reason=FinishReason.TOOL_CALLS),
    ]
    spec = make_spec(tools_bundle="core")
    recovered = RunnerKit([broken, text_script("다시 답할게요.")], spec=spec, tools=_EchoTools())
    failed = RunnerKit([broken, broken], spec=spec, tools=_EchoTools())

    _, recovered_result = await _run(recovered, "몇 시야?")
    _, failed_result = await _run(failed, "몇 시야?")

    assert recovered_result.outcome is TurnOutcome.COMPLETED
    assert "형식이 틀려" in recovered.engine.requests[1].messages[-1].text
    assert failed_result.stop_reason is StopReason.TOOL_FORMAT
    assert failed_result.outcome is TurnOutcome.LIMIT_REACHED


async def test_voice_turn_stops_at_the_time_limit() -> None:
    limits = LoopLimits(chat_turn_seconds=1.0)
    kit = RunnerKit(
        [text_script("첫 문장입니다. ", "둘째 문장입니다. ", "셋째 문장입니다.")],
        spec=make_spec(limits=limits),
        clock=FakeClock(step_seconds=0.3),
    )
    request = TurnRequest(
        turn_id="turn-1",
        mode=ExecutionMode.VOICE_CHAT,
        input_message=make_input(kit.assembler, "길게 말해 줘"),
    )

    events = [event async for event in kit.runner.run(request)]

    last = events[-1]
    assert isinstance(last, TurnCompleted)
    assert last.result.stop_reason is StopReason.TIME_LIMIT
    assert last.result.outcome is TurnOutcome.LIMIT_REACHED
    assert "셋째" not in last.result.answer


async def test_engine_failure_ends_the_turn_with_a_reason() -> None:
    kit = RunnerKit([EngineUnavailableError("접속 실패")])

    events, result = await _run(kit, "안녕")

    assert result.outcome is TurnOutcome.FAILED
    assert result.stop_reason is StopReason.ENGINE_UNAVAILABLE
    assert result.answer == ""
    assert kit.sink.traces[0].outcome is TurnOutcome.FAILED
    assert isinstance(events[-1], TurnCompleted)


async def test_oversized_input_fails_with_context_overflow() -> None:
    profile = make_profile(context=ContextLength(maximum=512, operating=512))
    kit = RunnerKit([], spec=make_spec(context=ContextBudget(answer=256)), profile=profile)

    _, result = await _run(kit, "아주 긴 입력 " * 200)

    assert result.stop_reason is StopReason.CONTEXT_OVERFLOW
    assert kit.engine.requests == []


async def test_cancelled_turn_leaves_a_cancelled_trace() -> None:
    kit = RunnerKit([text_script("첫 문장입니다. ", "둘째 문장입니다. ", "셋째 문장입니다.")])
    request = TurnRequest(
        turn_id="turn-1",
        mode=ExecutionMode.SCREEN_CHAT,
        input_message=make_input(kit.assembler, "길게 말해 줘"),
    )

    async with aclosing(kit.runner.run(request)) as stream:
        async for event in stream:
            if isinstance(event, AnswerDelta):
                break

    assert [trace.outcome for trace in kit.sink.traces] == [TurnOutcome.CANCELLED]


# ── 입력 기록 (TR-07) ──────────────────────────────────────────


async def test_the_input_of_the_last_model_call_is_recorded() -> None:
    kit = RunnerKit(
        [_tool_script(arguments='{"zone": "서울"}'), text_script("지금은 21시 14분이에요.")],
        spec=make_spec(tools_bundle="core"),
        tools=_EchoTools(),
    )

    await _run(kit, "지금 몇 시야?")

    # 답을 만든 마지막 호출에 넣은 것 그대로: 지시문, 이번 입력, 도구 호출과 그 결과, 도구 정의.
    [record] = kit.inputs.records
    last_request = kit.engine.requests[-1]
    assert record.turn_id == "turn-1"
    assert record.turn_index == 0
    assert record.messages == tuple(last_request.messages)
    assert [message.role for message in record.messages][-3:] == [
        Role.USER,
        Role.ASSISTANT,
        Role.TOOL,
    ]
    assert [tool.name for tool in record.tools] == ["clock"]
    assert record.generation == last_request.generation


async def test_no_input_is_recorded_when_the_model_was_never_called() -> None:
    profile = make_profile(context=ContextLength(maximum=512, operating=512))
    kit = RunnerKit([], spec=make_spec(context=ContextBudget(answer=256)), profile=profile)

    await _run(kit, "아주 긴 입력 " * 200)

    assert kit.inputs.records == []


async def test_no_input_is_recorded_for_a_cancelled_turn() -> None:
    kit = RunnerKit([text_script("첫 문장입니다. ", "둘째 문장입니다. ", "셋째 문장입니다.")])
    request = TurnRequest(
        turn_id="turn-1",
        mode=ExecutionMode.SCREEN_CHAT,
        input_message=make_input(kit.assembler, "길게 말해 줘"),
    )

    async with aclosing(kit.runner.run(request)) as stream:
        async for event in stream:
            if isinstance(event, AnswerDelta):
                break

    assert kit.inputs.records == []
