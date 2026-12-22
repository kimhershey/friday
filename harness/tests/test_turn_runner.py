"""
@file test_turn_runner.py
@description 턴 실행기(HRN-LOOP-01)가 답을 문장으로 내보내고, 한도와 오류와 취소를 다루는지 확인합니다.
@module harness.tests.test_turn_runner
"""

from collections.abc import AsyncGenerator, Sequence
from contextlib import aclosing

import pytest

from harness.context.assembler import ConversationState
from harness.engines.errors import (
    EngineResponseError,
    EngineTimeoutError,
    EngineUnavailableError,
)
from harness.engines.ports import (
    ChatRequest,
    EngineEvent,
    Finished,
    FinishReason,
    ReasoningDelta,
    TextDelta,
    ToolCallDelta,
    ToolDefinition,
    Usage,
)
from harness.engines.profile import ContextLength, ToolDelivery
from harness.engines.scripted import ScriptedEngine, text_script
from harness.loop.modes import ExecutionMode
from harness.loop.tools import ToolResult
from harness.loop.trace import StopReason, TurnOutcome
from harness.loop.turn_runner import (
    NO_ACTION_TOOL,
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
from harness.spec import ContextBudget, LoopLimits, ToolSettings
from harness.tests.support import FakeClock, RunnerKit, make_input, make_profile, make_spec


class _EchoTools:
    """부른 호출을 적어 두고 정한 결과를 돌려주는 도구 제공자."""

    def __init__(self, result: ToolResult | None = None, *, name: str = "clock") -> None:
        self.calls: list[ToolCall] = []
        self._result = result if result is not None else ToolResult(text="21:14")
        self._name = name

    async def list_tools(self, mode: ExecutionMode, *, turn_id: str) -> Sequence[ToolDefinition]:
        return (ToolDefinition(name=self._name, description="지금 시각을 알려 줍니다."),)

    async def execute(self, call: ToolCall, *, turn_id: str, mode: ExecutionMode) -> ToolResult:
        self.calls.append(call)
        return self._result


def _tool_script(name: str = "clock", arguments: str = "{}") -> list[EngineEvent]:
    """도구 호출 하나로 끝나는 대본을 만듭니다."""
    return [
        ToolCallDelta(index=0, id="call_1", name=name, arguments=arguments),
        Finished(reason=FinishReason.TOOL_CALLS),
    ]


async def _run(
    kit: RunnerKit, text: str, *, spoken: bool = False, **options: object
) -> tuple[list[TurnEvent], TurnResult]:
    """턴 하나를 끝까지 돌리고 사건과 결과를 내줍니다. `spoken`이면 말로 한 요청입니다."""
    source = Source.VOICE if spoken else Source.SCREEN
    request = TurnRequest(
        turn_id="turn-1",
        mode=ExecutionMode.SCREEN_CHAT,
        input_message=make_input(kit.assembler, text, source=source),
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

    events, result = await _run(kit, "지금 몇 시야?", spoken=True)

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
    # 실패한 호출은 다시 실행하므로, 같은 호출을 한도 넘게 되풀이하면 멈춥니다.
    tools = _EchoTools(ToolResult(text="시계를 읽지 못했습니다.", is_error=True))
    kit = RunnerKit(
        [_tool_script() for _ in range(3)],
        spec=make_spec(limits=limits, tools_bundle="core"),
        tools=tools,
    )

    _, result = await _run(kit, "몇 시야?")

    assert result.stop_reason is StopReason.REPEATED_TOOL_CALL
    assert len(tools.calls) == 2


async def test_a_call_that_succeeded_is_not_run_again_in_the_same_turn() -> None:
    tools = _EchoTools()
    kit = RunnerKit(
        [
            _tool_script("clock", '{"zone": "서울"}'),
            _tool_script("clock", '{"zone": "서울"}'),
            text_script("지금은 21시 14분이에요."),
        ],
        spec=make_spec(tools_bundle="core"),
        tools=tools,
    )

    events, result = await _run(kit, "지금 몇 시야?", spoken=True)

    # 같은 호출을 또 요청해도 실행하지 않고, 이미 했다고 모델에 알립니다(메모장이 여러 개 뜨지 않게).
    assert len(tools.calls) == 1
    assert sum(isinstance(event, ToolStarted) for event in events) == 1
    third_request = kit.engine.requests[2]
    assert third_request.messages[-1].role is Role.TOOL
    assert third_request.messages[-1].text.startswith(
        "[알림] 이번 요청에서 같은 도구를 같은 인자로 이미"
    )
    # 새로 할 일이 없으면 도구 없이 답을 받습니다.
    assert third_request.tools == ()
    assert result.answer == "지금은 21시 14분이에요."


async def test_text_from_separate_model_calls_is_shown_on_separate_lines() -> None:
    said_first: list[EngineEvent] = [
        TextDelta(text="확인하겠습니다."),
        ToolCallDelta(index=0, id="call_1", name="clock", arguments="{}"),
        Finished(reason=FinishReason.TOOL_CALLS),
    ]
    kit = RunnerKit(
        [said_first, text_script("지금은 오후 3시입니다.")],
        spec=make_spec(tools_bundle="core"),
        tools=_EchoTools(),
    )

    events, result = await _run(kit, "지금 몇 시야?", spoken=True)

    # 앞 호출의 안내와 뒤 호출의 답이 붙지 않게 줄을 바꿔 잇습니다. 저장하는 답에는 넣지 않습니다.
    shown = "".join(event.text for event in events if isinstance(event, AnswerDelta))
    assert shown == "확인하겠습니다.\n\n지금은 오후 3시입니다."
    assert result.answer == "지금은 오후 3시입니다."


async def test_a_refusal_that_ends_the_turn_stops_the_rest() -> None:
    refused = ToolResult(
        text="허락하지 않은 동작이라 하지 않았습니다.", is_error=True, ends_turn=True
    )
    tools = _EchoTools(refused)
    kit = RunnerKit(
        [_tool_script("write"), text_script("파일을 만들었습니다.")],
        spec=make_spec(tools_bundle="core"),
        tools=tools,
    )

    _, result = await _run(kit, "done.txt를 만들어 줘")

    # 거부된 뒤에는 모델을 다시 부르지 않아, 한 것처럼 답을 지어낼 틈이 없습니다.
    assert len(kit.engine.requests) == 1
    assert result.stop_reason is StopReason.TOOL_REFUSED
    assert result.outcome is not TurnOutcome.COMPLETED
    assert result.answer == ""


async def test_an_answer_set_by_a_tool_ends_the_turn_without_asking_the_model() -> None:
    stopped = ToolResult(
        text="[화면 조작: 멈춤] 창: 계산기",
        is_error=True,
        final_answer="계산기에서 화면 조작을 멈췄습니다. 아무 동작도 하지 않았습니다.",
    )
    said_first: list[EngineEvent] = [
        TextDelta(text="계산하겠습니다."),
        ToolCallDelta(index=0, id="call_1", name="clock", arguments="{}"),
        Finished(reason=FinishReason.TOOL_CALLS),
    ]
    kit = RunnerKit(
        [said_first, text_script("12 더하기 34의 결과는 46입니다.")],
        spec=make_spec(tools_bundle="core"),
        tools=_EchoTools(stopped),
    )

    events, result = await _run(kit, "계산기에서 12 더하기 34 계산해줘", spoken=True)

    # 멈춘 결과를 모델에 넘기면 하지 못한 일의 결과를 지어내므로, 모델을 다시 부르지 않습니다.
    assert len(kit.engine.requests) == 1
    shown = "".join(event.text for event in events if isinstance(event, AnswerDelta))
    assert shown == (
        "계산하겠습니다.\n\n계산기에서 화면 조작을 멈췄습니다. 아무 동작도 하지 않았습니다."
    )
    assert "46" not in shown
    assert result.outcome is TurnOutcome.COMPLETED
    assert result.stop_reason is None
    assert result.answer == "계산기에서 화면 조작을 멈췄습니다. 아무 동작도 하지 않았습니다."
    # 다음 턴이 무슨 일이 있었는지 알도록 도구 결과와 정해 준 답을 기록에 남깁니다.
    assert [message.role for message in result.new_messages] == [
        Role.USER,
        Role.ASSISTANT,
        Role.TOOL,
        Role.ASSISTANT,
    ]
    assert result.new_messages[-1].plain_text == result.answer


class _StopFirst:
    """첫 도구는 답을 정해 주고, 다른 도구는 부르면 적어 둡니다."""

    def __init__(self) -> None:
        self.calls: list[str] = []

    async def list_tools(self, mode: ExecutionMode, *, turn_id: str) -> Sequence[ToolDefinition]:
        return (
            ToolDefinition(name="operate", description="화면을 다룹니다."),
            ToolDefinition(name="open", description="프로그램을 엽니다."),
        )

    async def execute(self, call: ToolCall, *, turn_id: str, mode: ExecutionMode) -> ToolResult:
        self.calls.append(call.name)
        if call.name == "operate":
            return ToolResult(text="멈춤", is_error=True, final_answer="멈췄습니다.")
        return ToolResult(text="열었습니다.")


async def test_calls_after_a_tool_that_set_the_answer_are_not_run() -> None:
    both: list[EngineEvent] = [
        ToolCallDelta(index=0, id="call_1", name="operate", arguments="{}"),
        ToolCallDelta(index=1, id="call_2", name="open", arguments="{}"),
        Finished(reason=FinishReason.TOOL_CALLS),
    ]
    tools = _StopFirst()
    kit = RunnerKit([both], spec=make_spec(tools_bundle="core"), tools=tools)

    _, result = await _run(kit, "계산하고 메모장 열어줘")

    assert tools.calls == ["operate"]
    # 실행하지 않은 호출에도 결과를 남겨, 다음 턴의 기록에서 호출과 결과의 짝이 맞게 합니다.
    results = [message for message in result.new_messages if message.role is Role.TOOL]
    assert [message.tool_call_id for message in results] == ["call_1", "call_2"]
    assert "실행하지 않았습니다" in results[1].plain_text
    assert result.answer == "멈췄습니다."


async def test_a_call_that_failed_is_run_again() -> None:
    tools = _EchoTools(ToolResult(text="시계를 읽지 못했습니다.", is_error=True))
    kit = RunnerKit(
        [_tool_script(), _tool_script(), text_script("시각을 알 수 없어요.")],
        spec=make_spec(tools_bundle="core"),
        tools=tools,
    )

    await _run(kit, "지금 몇 시야?")

    # 실패한 호출만 다시 실행합니다.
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


def _cut_script(*chunks: str) -> list[EngineEvent]:
    """출력 한도에 닿아 끊긴 응답의 대본을 만듭니다."""
    events: list[EngineEvent] = [TextDelta(chunk) for chunk in chunks]
    events.append(
        Finished(reason=FinishReason.LENGTH, usage=Usage(prompt_tokens=100, completion_tokens=10))
    )
    return events


async def test_answer_cut_at_the_output_limit_is_continued_as_one_answer() -> None:
    kit = RunnerKit(
        [
            _cut_script("고양이는 낮에 오래 잡니다. ", "밤이 되면 사냥을 나서는 습"),
            [
                TextDelta("밤에는 사냥하러 돌아다닙니다. 이상입니다."),
                Finished(
                    reason=FinishReason.STOP,
                    usage=Usage(prompt_tokens=110, completion_tokens=7),
                ),
            ],
        ]
    )

    events, result = await _run(kit, "길게 설명해 줘")

    # 끝맺지 못한 문장은 내보내지 않고, 이어 쓴 응답을 줄을 바꿔 잇습니다.
    deltas = [event.text for event in events if isinstance(event, AnswerDelta)]
    assert deltas == [
        "고양이는 낮에 오래 잡니다. ",
        "\n\n밤에는 사냥하러 돌아다닙니다. ",
        "이상입니다.",
    ]
    assert result.outcome is TurnOutcome.COMPLETED
    assert result.stop_reason is None
    assert (
        result.answer == "고양이는 낮에 오래 잡니다.\n\n밤에는 사냥하러 돌아다닙니다. 이상입니다."
    )
    # 답은 메시지 하나로 남고, 토큰 수는 두 응답의 것을 더합니다.
    assert [message.role for message in result.new_messages] == [Role.USER, Role.ASSISTANT]
    assert result.new_messages[-1].meta.token_count == 17
    # 이어 쓰라는 요청은 끊긴 데까지의 답과 알림을 함께 받습니다.
    sent = kit.engine.requests[1].messages
    assert [message.role for message in sent[-2:]] == [Role.ASSISTANT, Role.USER]
    assert sent[-2].plain_text == "고양이는 낮에 오래 잡니다. "
    assert "끊겼습니다" in sent[-1].text
    assert [call.finish_reason for call in result.trace.model_calls] == ["length", "stop"]


async def test_answer_cut_too_many_times_keeps_what_was_written() -> None:
    limits = LoopLimits(length_continuations=1)
    kit = RunnerKit(
        [
            _cut_script("봄에는 꽃이 핍니다. 여름에는 비"),
            _cut_script("가을에는 단풍이 듭니다. 겨울에는 눈"),
        ],
        spec=make_spec(limits=limits),
    )

    _, result = await _run(kit, "길게 설명해 줘")

    # 더 이어 쓰지 못하면 끝맺지 못한 문장까지 그대로 내보내고 여기까지를 답으로 합니다.
    assert result.outcome is TurnOutcome.COMPLETED
    assert result.answer == "봄에는 꽃이 핍니다.\n\n가을에는 단풍이 듭니다. 겨울에는 눈"
    assert len(kit.engine.requests) == 2
    assert [message.role for message in result.new_messages] == [Role.USER, Role.ASSISTANT]


async def test_thinking_that_used_up_the_output_limit_is_asked_to_answer() -> None:
    kit = RunnerKit(
        [
            [ReasoningDelta("길게 생각한다."), Finished(reason=FinishReason.LENGTH)],
            text_script("네, 맞습니다."),
        ]
    )

    _, result = await _run(kit, "맞아?")

    assert result.answer == "네, 맞습니다."
    assert [message.role for message in result.new_messages] == [Role.USER, Role.ASSISTANT]
    # 글이 없던 응답은 턴에 넣지 않고, 생각을 줄이라고만 알립니다.
    sent = kit.engine.requests[1].messages
    assert [message.role for message in sent[-2:]] == [Role.USER, Role.USER]
    assert "생각은 짧게" in sent[-1].text


async def test_tool_call_cut_at_the_output_limit_is_told_to_be_shorter() -> None:
    kit = RunnerKit(
        [
            [
                ToolCallDelta(index=0, id="call_a", name="clock", arguments='{"zone": "Asia'),
                Finished(reason=FinishReason.LENGTH),
            ],
            text_script("지금은 세 시입니다."),
        ],
        spec=make_spec(tools_bundle="core"),
        tools=_EchoTools(),
    )

    _, result = await _run(kit, "몇 시야?")

    assert result.answer == "지금은 세 시입니다."
    assert "길이 한도" in kit.engine.requests[1].messages[-1].text


async def test_engine_failure_ends_the_turn_with_a_reason() -> None:
    # 한 번 다시 불러도 접속하지 못하면 실패로 끝냅니다.
    kit = RunnerKit([EngineUnavailableError("접속 실패"), EngineUnavailableError("접속 실패")])

    events, result = await _run(kit, "안녕")

    assert result.outcome is TurnOutcome.FAILED
    assert result.stop_reason is StopReason.ENGINE_UNAVAILABLE
    assert result.answer == ""
    assert kit.sink.traces[0].outcome is TurnOutcome.FAILED
    assert isinstance(events[-1], TurnCompleted)
    assert len(kit.engine.requests) == 2


@pytest.mark.parametrize(
    "failure",
    [
        EngineUnavailableError("접속 실패"),
        EngineResponseError("연결이 끊겼습니다"),
        EngineResponseError("모델을 올리는 중", status_code=503),
    ],
)
async def test_passing_engine_failure_is_retried_once_before_anything_is_sent(
    failure: Exception,
) -> None:
    kit = RunnerKit([failure, text_script("네, 말씀하십시오.")])

    events, result = await _run(kit, "안녕")

    # 잠깐 기다렸다 다시 불러 답합니다. 사용자는 끊긴 것을 모릅니다.
    assert result.outcome is TurnOutcome.COMPLETED
    assert result.answer == "네, 말씀하십시오."
    assert kit.sleeps == [0.5]
    assert [event.text for event in events if isinstance(event, AnswerDelta)] == [
        "네, 말씀하십시오."
    ]
    # 끊긴 호출은 버린 호출로 실행 기록에 남습니다.
    calls = result.trace.model_calls
    assert [(call.discarded, call.finish_reason) for call in calls] == [
        (True, "engine_error"),
        (False, "stop"),
    ]


@pytest.mark.parametrize(
    ("failure", "reason"),
    [
        (EngineTimeoutError("제때 답하지 않음"), StopReason.ENGINE_TIMEOUT),
        (EngineResponseError("요청이 틀림", status_code=400), StopReason.ENGINE_ERROR),
    ],
)
async def test_engine_failure_that_would_repeat_is_not_retried(
    failure: Exception, reason: StopReason
) -> None:
    kit = RunnerKit([failure])

    _, result = await _run(kit, "안녕")

    assert result.stop_reason is reason
    assert kit.sleeps == []
    assert len(kit.engine.requests) == 1


async def test_engine_failure_after_the_answer_started_is_not_retried() -> None:
    class _CutEngine(ScriptedEngine):
        """글을 한 조각 보낸 뒤 연결이 끊기는 엔진."""

        async def stream_chat(self, request: ChatRequest) -> AsyncGenerator[EngineEvent]:
            self.requests.append(request)
            yield TextDelta("오늘 날씨는 맑습니다. ")
            yield TextDelta("내일은 ")
            raise EngineResponseError("연결이 끊겼습니다")

    kit = RunnerKit([], engine=_CutEngine(make_profile(), []))

    events, result = await _run(kit, "날씨 알려 줘")

    # 이미 내보낸 말이 있으면 다시 부르지 않습니다. 같은 말이 두 번 나가면 안 됩니다.
    assert result.stop_reason is StopReason.ENGINE_ERROR
    assert kit.sleeps == []
    assert len(kit.engine.requests) == 1
    assert [event.text for event in events if isinstance(event, AnswerDelta)] == [
        "오늘 날씨는 맑습니다. "
    ]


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


def _spoken_script(reasoning: str, text: str) -> list[EngineEvent]:
    """생각한 뒤 도구를 부르지 않고 말로만 답하는 대본을 만듭니다."""
    return [ReasoningDelta(reasoning), TextDelta(text), Finished(reason=FinishReason.STOP)]


async def test_spoken_answer_gets_its_tool_from_a_separate_step() -> None:
    tools = _EchoTools()
    kit = RunnerKit(
        [
            _spoken_script("시각을 물었으니 `clock`을 부른다.", "시각을 확인하겠습니다."),
            _tool_script(),
            text_script("지금은 21시 14분이에요."),
        ],
        spec=make_spec(tools_bundle="core"),
        tools=tools,
    )

    events, result = await _run(kit, "지금 몇 시야?", spoken=True)

    # 1. 응답: 먼저 낸 말은 버리지 않습니다.
    answers = [event.text for event in events if isinstance(event, AnswerDelta)]
    assert answers == ["시각을 확인하겠습니다.", "\n\n지금은 21시 14분이에요."]
    assert AnswerRestarted not in [type(event) for event in events]
    # 2. 도구 실행: 생각에 나온 도구와 '할 일 없음'만 주고 도구 호출만 받습니다.
    step = kit.engine.requests[1]
    assert step.require_tool
    assert [tool.name for tool in step.tools] == ["clock", NO_ACTION_TOOL.name]
    assert len(tools.calls) == 1
    # 받은 도구 호출은 먼저 낸 말에 이어 붙여, 한 번의 답에서 말하고 부른 것처럼 남깁니다.
    assert [message.role for message in result.new_messages] == [
        Role.USER,
        Role.ASSISTANT,
        Role.TOOL,
        Role.ASSISTANT,
    ]
    assert result.new_messages[1].text == "시각을 확인하겠습니다."
    assert result.new_messages[1].tool_calls[0].name == "clock"
    assert result.answer == "지금은 21시 14분이에요."
    assert result.trace.tool_steps == 1
    assert [call.tool_step for call in result.trace.model_calls] == [False, True, False]


async def test_choosing_no_action_keeps_the_spoken_answer() -> None:
    tools = _EchoTools()
    kit = RunnerKit(
        [
            _spoken_script("`clock`은 필요 없다. 인사만 하면 된다.", "안녕하세요."),
            _tool_script(name=NO_ACTION_TOOL.name),
        ],
        spec=make_spec(tools_bundle="core"),
        tools=tools,
    )

    _, result = await _run(kit, "안녕")

    assert tools.calls == []
    assert result.answer == "안녕하세요."
    assert result.trace.tool_steps == 1
    assert result.new_messages[1].tool_calls == ()


async def test_claim_without_reasoning_offers_every_tool() -> None:
    kit = RunnerKit(
        [text_script("시계를 열겠습니다."), _tool_script(), text_script("21시 14분이에요.")],
        spec=make_spec(tools_bundle="core"),
        tools=_EchoTools(),
    )

    _, result = await _run(kit, "시계 열어 줘")

    assert [tool.name for tool in kit.engine.requests[1].tools] == ["clock", NO_ACTION_TOOL.name]
    assert result.answer == "21시 14분이에요."


async def test_tool_step_is_not_called_when_nothing_points_to_a_tool() -> None:
    plain = RunnerKit(
        [_spoken_script("더하기만 하면 된다.", "15입니다.")],
        spec=make_spec(tools_bundle="core"),
        tools=_EchoTools(),
    )
    _, plain_result = await _run(plain, "7 더하기 8은?")
    assert plain_result.trace.tool_steps == 0
    assert len(plain.engine.requests) == 1

    # 이번 턴에 이미 쓴 도구는 결과를 전하는 말이므로 다시 실행하지 않습니다.
    after_tool = RunnerKit(
        [_tool_script(), _spoken_script("`clock` 결과를 전한다.", "시계를 열었습니다.")],
        spec=make_spec(tools_bundle="core"),
        tools=_EchoTools(),
    )
    _, after_result = await _run(after_tool, "시계 열어 줘")
    assert after_result.trace.tool_steps == 0
    assert len(after_tool.engine.requests) == 2


class _TwoTools(_EchoTools):
    """찾기와 실행, 도구 두 개를 주는 제공자."""

    async def list_tools(self, mode: ExecutionMode, *, turn_id: str) -> Sequence[ToolDefinition]:
        return (
            ToolDefinition(name="find", description="찾습니다."),
            ToolDefinition(name="launch", description="실행합니다."),
        )


async def test_next_step_spoken_after_a_tool_gets_only_the_unused_tools() -> None:
    tools = _TwoTools()
    kit = RunnerKit(
        [
            _tool_script(name="find"),
            _spoken_script("`find`로 찾았으니 이제 `launch`로 실행한다.", "실행하겠습니다."),
            _tool_script(name="launch"),
            text_script("실행했습니다."),
        ],
        spec=make_spec(tools_bundle="core"),
        tools=tools,
    )

    _, result = await _run(kit, "찾아서 실행해 줘")

    assert [call.name for call in tools.calls] == ["find", "launch"]
    # 이미 쓴 `find`는 생각에 나왔어도 주지 않습니다.
    assert [tool.name for tool in kit.engine.requests[2].tools] == ["launch", NO_ACTION_TOOL.name]
    assert result.answer == "실행했습니다."
    assert result.trace.tool_steps == 1


async def test_a_promise_about_work_already_done_runs_no_other_tool() -> None:
    tools = _TwoTools()
    kit = RunnerKit(
        [
            _tool_script(name="find"),
            _spoken_script("`find`를 불러 기억해 두었다. 결과를 알린다.", "기억하겠습니다."),
        ],
        spec=make_spec(tools_bundle="core"),
        tools=tools,
    )

    _, result = await _run(kit, "기억해 줘")

    # 생각이 이미 실행한 `find`만 가리키므로 "하겠습니다"는 한 일을 두고 한 말입니다.
    assert [call.name for call in tools.calls] == ["find"]
    assert result.trace.tool_steps == 0
    assert result.answer == "기억하겠습니다."


async def test_a_promise_to_go_on_with_the_page_gets_the_page_tool_again() -> None:
    tools = _TwoTools(ToolResult(text="검색 결과 페이지", is_repeatable=True, operates_page=True))
    kit = RunnerKit(
        [
            _tool_script(name="find", arguments='{"element": 4}'),
            _spoken_script("`find`로 검색했다. 이제 `find`로 영상을 누른다.", "재생하겠습니다."),
            _tool_script(name="find", arguments='{"element": 31}'),
            text_script("스텔라장의 노래를 틀었습니다."),
        ],
        spec=make_spec(tools_bundle="core"),
        tools=tools,
    )

    _, result = await _run(kit, "유튜브에서 스텔라장 노래 틀어줘")

    # 페이지를 다루는 도구는 이미 썼어도 다음 단계(결과 누르기)를 위해 다시 줍니다.
    assert [tool.name for tool in kit.engine.requests[2].tools] == ["find", NO_ACTION_TOOL.name]
    assert [call.arguments["element"] for call in tools.calls] == [4, 31]
    assert result.answer.endswith("스텔라장의 노래를 틀었습니다.")


class _PageTools(_EchoTools):
    """웹 페이지를 다루는 도구 둘(누르기와 화면 조작)을 주는 제공자."""

    async def list_tools(self, mode: ExecutionMode, *, turn_id: str) -> Sequence[ToolDefinition]:
        return (
            ToolDefinition(
                name="click",
                description="누릅니다.",
                parameters={"type": "object", "properties": {"element": {"type": "integer"}}},
            ),
            ToolDefinition(
                name="operate",
                description="화면을 다룹니다.",
                parameters={"type": "object", "properties": {"goal": {"type": "string"}}},
            ),
        )


async def test_an_argument_written_as_text_is_not_said_and_the_page_work_goes_on() -> None:
    tools = _PageTools(ToolResult(text="유튜브", is_repeatable=True, operates_page=True))
    kit = RunnerKit(
        [
            _tool_script(name="click", arguments='{"element": 4}'),
            _spoken_script(
                "`click`으로 검색창을 눌렀다.", "goal: 검색창에 스텔라장 노래를 입력한다."
            ),
            _tool_script(name="click", arguments='{"element": 31}'),
            text_script("노래를 틀었습니다."),
        ],
        spec=make_spec(tools_bundle="core"),
        tools=tools,
    )

    events, result = await _run(kit, "유튜브에서 스텔라장 노래 틀어줘")

    # 인자를 글로 적은 줄은 사용자에게 하는 말이 아니라 내보내지 않고, 페이지 일을 이어 갑니다.
    answers = [event.text for event in events if isinstance(event, AnswerDelta)]
    assert answers == ["노래를 틀었습니다."]
    assert [tool.name for tool in kit.engine.requests[2].tools] == ["click", NO_ACTION_TOOL.name]
    assert [call.arguments["element"] for call in tools.calls] == [4, 31]
    assert result.answer == "노래를 틀었습니다."


async def test_listed_items_left_over_go_to_the_tool_that_took_the_first_one() -> None:
    tools = _TwoTools()
    kit = RunnerKit(
        [
            _tool_script(name="launch", arguments='{"text": "메모장"}'),
            _spoken_script(
                "`launch`로 메모장을 켰다.", "계산기를 켰습니다. 이제 그림판을 켜겠습니다."
            ),
            _tool_script(name="launch", arguments='{"text": "계산기"}'),
            _tool_script(name="launch", arguments='{"text": "그림판"}'),
            text_script("모두 켰습니다."),
        ],
        spec=make_spec(tools_bundle="core"),
        tools=tools,
    )

    events, result = await _run(kit, "메모장, 계산기, 그림판 순서대로 켜줘")

    # 이미 쓴 `launch`라도 남은 계산기와 그림판을 위해 다시 줍니다.
    assert [tool.name for tool in kit.engine.requests[2].tools] == ["launch", NO_ACTION_TOOL.name]
    assert [call.arguments["text"] for call in tools.calls] == ["메모장", "계산기", "그림판"]
    # 계산기를 켜기 전에 한 "켰습니다"는 내보내지 않습니다.
    answers = [event.text for event in events if isinstance(event, AnswerDelta)]
    assert answers == ["모두 켰습니다."]
    assert result.answer == "모두 켰습니다."


async def test_a_guess_said_before_looking_with_a_tool_is_not_said() -> None:
    tools = _EchoTools()
    kit = RunnerKit(
        [
            _spoken_script("`clock`으로 시각을 본다.", "지금은 9시입니다."),
            _tool_script(),
            text_script("지금은 21시 14분입니다."),
        ],
        spec=make_spec(tools_bundle="core"),
        tools=tools,
    )

    events, result = await _run(kit, "지금 몇 시야?", spoken=True)

    # 도구를 보기 전에 한 짐작("9시")은 도구 실행 단계가 도구를 받았으므로 내보내지 않습니다.
    answers = [event.text for event in events if isinstance(event, AnswerDelta)]
    assert answers == ["지금은 21시 14분입니다."]
    assert result.answer == "지금은 21시 14분입니다."


async def test_an_answer_that_needs_no_tool_after_all_is_said() -> None:
    kit = RunnerKit(
        [_spoken_script("`clock`은 필요 없다. 인사만 하면 된다.", "안녕하세요. 좋은 밤입니다.")],
        spec=make_spec(tools_bundle="core"),
        tools=_EchoTools(),
    )
    kit.engine.scripts.append(_tool_script(name=NO_ACTION_TOOL.name))

    events, result = await _run(kit, "안녕")

    # 잡아 두었던 문장은 도구 실행 단계가 '할 일 없음'을 고르면 그대로 내보냅니다.
    answers = [event.text for event in events if isinstance(event, AnswerDelta)]
    assert "".join(answers) == "안녕하세요. 좋은 밤입니다."
    assert result.answer == "안녕하세요. 좋은 밤입니다."


async def test_arguments_fixed_by_the_tool_side_are_what_the_model_sees_it_called() -> None:
    fixed = {"text": "\n반가워"}
    tools = _EchoTools(ToolResult(text="적었습니다(줄바꿈 1번).", arguments=fixed))
    kit = RunnerKit(
        [_tool_script(arguments='{"text": "반가워"}'), text_script("적었습니다.")],
        spec=make_spec(tools_bundle="core"),
        tools=tools,
    )

    _, result = await _run(kit, "한 줄 더 반가워라고 써줘")

    # 다음 모델 호출의 기록에는 실제로 실행한 인자가 보여, 결과와 어긋나 보이지 않습니다.
    [called] = [m for m in kit.engine.requests[1].messages if m.tool_calls]
    assert [call.arguments for call in called.tool_calls] == [fixed]
    assert result.answer == "적었습니다."


async def test_calling_again_with_the_arguments_the_tool_side_ran_is_not_run_again() -> None:
    tools = _EchoTools(ToolResult(text="적었습니다(줄바꿈 1번).", arguments={"text": "\n반가워"}))
    kit = RunnerKit(
        [
            _tool_script(arguments='{"text": "반가워"}'),
            _tool_script(arguments='{"text": "\\n반가워"}'),
            text_script("적었습니다."),
        ],
        spec=make_spec(tools_bundle="core"),
        tools=tools,
    )

    _, result = await _run(kit, "한 줄 더 반가워라고 써줘")

    # 기록에 보인 인자를 그대로 베껴 다시 불러도 이미 한 일이라 두 번 적지 않습니다.
    assert len(tools.calls) == 1
    assert result.answer == "적었습니다."


async def test_thinking_written_in_english_as_the_answer_is_not_said() -> None:
    kit = RunnerKit(
        [
            text_script(
                "*   The tool result indicated a warning, so I should not call the tool again. "
                "좋은 하루 보내십시오. Microsoft Edge WebView2 Runtime Update Service."
            )
        ],
        spec=make_spec(tools_bundle="core"),
        tools=_EchoTools(),
    )

    events, result = await _run(kit, "한 줄 더 반가워라고 써줘")

    # 한국어로 물었는데 영어로 적은 생각 문장은 빼고, 한국어 문장과 이름은 그대로 둡니다.
    shown = "".join(event.text for event in events if isinstance(event, AnswerDelta))
    assert "tool result" not in shown
    assert "좋은 하루 보내십시오." in shown
    assert "Microsoft Edge WebView2" in shown
    assert "tool result" not in result.answer


async def test_a_copied_situation_block_is_not_said() -> None:
    kit = RunnerKit(
        [
            text_script(
                "<situation>\n시각: 2026-12-17 목요일 01:13\n입력: 화면\n</situation>\n\n"
                "어떤 메모장 창인지 알려 주십시오."
            )
        ],
        spec=make_spec(tools_bundle="core"),
        tools=_EchoTools(),
    )

    events, result = await _run(kit, "메모장 창 최대화해줘")

    # 하네스가 붙인 상황 블록을 베껴 쓴 부분은 빼고 나머지만 답합니다.
    shown = "".join(event.text for event in events if isinstance(event, AnswerDelta))
    assert "situation" not in shown
    assert "시각:" not in shown
    assert result.answer.strip() == "어떤 메모장 창인지 알려 주십시오."


async def test_english_is_said_when_the_user_asks_for_it() -> None:
    answer = "This is the sentence that you asked me to translate into English."
    kit = RunnerKit([text_script(answer)], spec=make_spec(tools_bundle="core"), tools=_EchoTools())

    _, result = await _run(kit, "이 문장을 영어로 번역해 줘")

    assert result.answer == answer


async def test_tool_step_can_be_turned_off_or_unavailable() -> None:
    script = [_spoken_script("`clock`을 부른다.", "시계를 열겠습니다.")]
    off = make_spec(tools_bundle="core").model_copy(
        update={"tools": ToolSettings(bundle="core", separate_step=False)}
    )
    turned_off = RunnerKit(script, spec=off, tools=_EchoTools())
    # 도구를 글 규약으로 넘기는 프로필은 엔진에 도구 호출을 강제할 수 없습니다.
    text_delivery = RunnerKit(
        script,
        spec=make_spec(tools_bundle="core"),
        profile=make_profile(tool_delivery=ToolDelivery.TEXT),
        tools=_EchoTools(),
    )

    for kit in (turned_off, text_delivery):
        _, result = await _run(kit, "시계 열어 줘")
        assert result.answer == "시계를 열겠습니다."
        assert result.trace.tool_steps == 0
        assert len(kit.engine.requests) == 1


async def test_engine_failure_in_tool_step_keeps_the_answer() -> None:
    kit = RunnerKit(
        [_spoken_script("`clock`을 부른다.", "시계를 열겠습니다."), EngineUnavailableError("꺼짐")],
        spec=make_spec(tools_bundle="core"),
        tools=_EchoTools(),
    )

    _, result = await _run(kit, "시계 열어 줘")

    assert result.outcome is TurnOutcome.COMPLETED
    assert result.answer == "시계를 열겠습니다."
    assert result.trace.model_calls[1].tool_step


async def test_tool_call_written_as_text_is_not_shown_and_the_step_runs_it() -> None:
    tools = _EchoTools()
    leaked = 'clock{zone:<|"|>서울<|"|>}<tool_call|>'
    kit = RunnerKit(
        [
            _spoken_script("`clock`을 부른다.", leaked),
            _tool_script(),
            text_script("21시 14분이에요."),
        ],
        spec=make_spec(tools_bundle="core"),
        profile=make_profile(neutralize=("<tool_call|>", '<|"|>')),
        tools=tools,
    )

    events, result = await _run(kit, "몇 시야?")

    shown = "".join(event.text for event in events if isinstance(event, AnswerDelta))
    assert shown == "21시 14분이에요."
    assert result.new_messages[1].text == ""
    assert len(tools.calls) == 1


async def test_next_step_claimed_without_naming_a_tool_gets_every_unused_tool() -> None:
    tools = _TwoTools()
    kit = RunnerKit(
        [
            _tool_script(name="find"),
            _spoken_script("찾았으니 이제 실행 단추를 누른다.", "실행 단추를 누르겠습니다."),
            _tool_script(name="launch"),
            text_script("실행했습니다."),
        ],
        spec=make_spec(tools_bundle="core"),
        tools=tools,
    )

    await _run(kit, "찾아서 실행해 줘")

    assert [tool.name for tool in kit.engine.requests[2].tools] == ["launch", NO_ACTION_TOOL.name]
    assert [call.name for call in tools.calls] == ["find", "launch"]


async def test_first_answer_with_reasoning_but_no_tool_name_is_left_alone() -> None:
    kit = RunnerKit(
        [_spoken_script("인사에 답한다.", "네, 오늘은 여기까지 하겠습니다.")],
        spec=make_spec(tools_bundle="core"),
        tools=_EchoTools(),
    )

    _, result = await _run(kit, "고마워, 오늘은 여기까지 할게")

    assert result.trace.tool_steps == 0
    assert len(kit.engine.requests) == 1


async def test_report_of_finished_steps_does_not_call_more_tools() -> None:
    kit = RunnerKit(
        [
            _tool_script(name="find"),
            _tool_script(name="launch"),
            _spoken_script("다 했다. 결과를 알린다.", "찾아서 실행했습니다."),
        ],
        spec=make_spec(tools_bundle="core"),
        tools=_TwoTools(),
    )

    _, result = await _run(kit, "찾아서 실행해 줘")

    assert result.trace.tool_steps == 0
    assert result.answer == "찾아서 실행했습니다."


def _planned_call_script(reasoning: str, name: str) -> list[EngineEvent]:
    """생각한 뒤 도구 하나를 부르는 대본을 만듭니다."""
    return [
        ReasoningDelta(reasoning),
        ToolCallDelta(index=0, id="call_1", name=name, arguments="{}"),
        Finished(reason=FinishReason.TOOL_CALLS),
    ]


async def test_repeating_a_finished_call_moves_on_to_the_tool_named_in_reasoning() -> None:
    tools = _TwoTools()
    kit = RunnerKit(
        [
            _planned_call_script("`find`로 찾은 뒤 `launch`로 실행한다.", "find"),
            _planned_call_script("먼저 `find`를 부른다.", "find"),
            _tool_script(name="launch"),
            text_script("찾아서 실행했습니다."),
        ],
        spec=make_spec(tools_bundle="core"),
        tools=tools,
    )

    _, result = await _run(kit, "찾아서 실행해 줘")

    # 되풀이한 `find`는 다시 실행하지 않고, 생각에서 쓰기로 한 `launch`를 도구 실행 단계로 받아 실행합니다.
    assert [call.name for call in tools.calls] == ["find", "launch"]
    step = kit.engine.requests[2]
    assert step.require_tool
    assert [tool.name for tool in step.tools] == ["launch", NO_ACTION_TOOL.name]
    assert result.trace.tool_steps == 1
    assert result.answer == "찾아서 실행했습니다."


async def test_repeating_without_a_planned_next_tool_leaves_the_answer_to_the_model() -> None:
    tools = _TwoTools()
    kit = RunnerKit(
        [
            _planned_call_script("`find`를 부른다.", "find"),
            _planned_call_script("`find`를 다시 부른다.", "find"),
            text_script("찾았습니다."),
        ],
        spec=make_spec(tools_bundle="core"),
        tools=tools,
    )

    _, result = await _run(kit, "찾아 줘")

    assert [call.name for call in tools.calls] == ["find"]
    assert result.trace.tool_steps == 0
    assert result.answer == "찾았습니다."


async def test_saying_it_is_done_does_not_run_a_tool_only_weighed_in_earlier_reasoning() -> None:
    tools = _TwoTools()
    kit = RunnerKit(
        [
            _planned_call_script("`find`를 쓰거나 `launch`를 쓸 수 있다. `find`로 한다.", "find"),
            _spoken_script("다 했다고 알린다.", "찾았습니다."),
        ],
        spec=make_spec(tools_bundle="core"),
        tools=tools,
    )

    _, result = await _run(kit, "찾아 줘")

    # 앞선 생각이 대안으로 따져 본 도구(`launch`)를, 다 했다는 답 뒤에 따로 실행하지 않습니다.
    assert len(kit.engine.requests) == 2
    assert [call.name for call in tools.calls] == ["find"]
    assert result.answer == "찾았습니다."


async def test_claiming_to_have_written_text_no_tool_got_runs_the_planned_tool() -> None:
    tools = _TwoTools()
    kit = RunnerKit(
        [
            _planned_call_script("`find`로 연 뒤 `launch`로 가나다를 넣는다.", "find"),
            _spoken_script("알린다.", "가나다라고 넣었습니다."),
            _tool_script(name="launch", arguments='{"text": "가나다"}'),
            text_script("넣었습니다."),
        ],
        spec=make_spec(tools_bundle="core"),
        tools=tools,
    )

    _, result = await _run(kit, "가나다라고 넣어 줘")

    # 사용자가 준 글('가나다')을 넣었다고 답했는데 어느 도구도 그 글을 받지 않았으면, 앞선 생각에서
    # 쓰기로 한 도구를 주고 실행합니다.
    assert [tool.name for tool in kit.engine.requests[2].tools] == ["launch", NO_ACTION_TOOL.name]
    assert [call.name for call in tools.calls] == ["find", "launch"]
    assert result.answer == "넣었습니다."


async def test_the_rest_of_the_given_text_goes_to_the_tool_that_took_the_first_part() -> None:
    tools = _TwoTools()
    kit = RunnerKit(
        [
            [
                ReasoningDelta("`launch`로 적는다. `find`로 파일을 만들 수도 있다."),
                ToolCallDelta(index=0, id="call_1", name="launch", arguments='{"text": "할 일"}'),
                Finished(reason=FinishReason.TOOL_CALLS),
            ],
            _spoken_script("알린다.", "우유 사기라고 넣었습니다."),
            _tool_script(name="launch", arguments='{"text": "\\n우유 사기"}'),
            text_script("넣었습니다."),
        ],
        spec=make_spec(tools_bundle="core"),
        tools=tools,
    )

    events, result = await _run(kit, "할 일이라고 쓰고 다음 줄에 우유 사기라고 써 줘")

    # '할 일'을 받은 도구가 '우유 사기'도 맡습니다. 대안으로만 생각한 `find`는 주지 않습니다.
    assert [tool.name for tool in kit.engine.requests[2].tools] == ["launch", NO_ACTION_TOOL.name]
    assert [call.name for call in tools.calls] == ["launch", "launch"]
    # 도구 실행 단계가 도구를 받았으므로, 그 전에 한 "넣었습니다"는 내보내지도 기록하지도 않습니다.
    answers = [event.text for event in events if isinstance(event, AnswerDelta)]
    assert answers == ["넣었습니다."]
    assert "우유 사기라고 넣었습니다" not in "".join(
        m.text for m in kit.engine.requests[3].messages
    )
    assert result.answer == "넣었습니다."


async def test_saying_it_is_done_does_not_run_a_tool_named_while_looking_back() -> None:
    tools = _TwoTools()
    kit = RunnerKit(
        [
            _tool_script(name="find"),
            _spoken_script(
                "앞서 `launch`로 만들었고 이번에 `find`로 찾았다. 알린다.", "찾았습니다."
            ),
        ],
        spec=make_spec(tools_bundle="core"),
        tools=tools,
    )

    _, result = await _run(kit, "찾아 줘")

    # 끝난 일을 알리는 답의 생각이 지난 일을 되짚으며 이름을 댄 도구는 실행하지 않습니다.
    assert len(kit.engine.requests) == 2
    assert [call.name for call in tools.calls] == ["find"]
    assert result.answer == "찾았습니다."


async def test_a_tool_call_written_as_text_is_not_shown_and_is_run_as_a_call() -> None:
    tools = _EchoTools()
    kit = RunnerKit(
        [
            [TextDelta('clock(zone="Asia/Seoul")'), Finished(reason=FinishReason.STOP)],
            _tool_script(),
            text_script("지금은 21시 14분입니다."),
        ],
        spec=make_spec(tools_bundle="core"),
        tools=tools,
    )

    events, result = await _run(kit, "지금 몇 시야?", spoken=True)

    # 답에 글로 적은 도구 호출은 사용자에게 보이지 않고, 도구 실행 단계가 그 도구로 실제로 부릅니다.
    answers = [event.text for event in events if isinstance(event, AnswerDelta)]
    assert all("clock(" not in text for text in answers)
    assert [tool.name for tool in kit.engine.requests[1].tools] == ["clock", NO_ACTION_TOOL.name]
    assert [call.name for call in tools.calls] == ["clock"]
    assert result.answer == "지금은 21시 14분입니다."


async def test_a_sentence_naming_a_tool_is_still_shown() -> None:
    tools = _EchoTools()
    kit = RunnerKit(
        [text_script("clock 도구로 시각을 볼 수 있습니다.")],
        spec=make_spec(tools_bundle="core"),
        tools=tools,
    )

    _, result = await _run(kit, "무엇을 할 수 있어?")

    assert result.answer == "clock 도구로 시각을 볼 수 있습니다."


async def test_repeating_with_nothing_left_to_do_gets_an_answer_without_tools() -> None:
    tools = _TwoTools()
    kit = RunnerKit(
        [
            _planned_call_script("`find`로 찾는다.", "find"),
            _planned_call_script("`find`를 다시 부른다.", "find"),
            text_script("찾았습니다."),
        ],
        spec=make_spec(tools_bundle="core"),
        tools=tools,
    )

    _, result = await _run(kit, "찾아 줘")

    # 할 일이 끝났는데 성공한 호출만 되풀이하면, 한도까지 되풀이하지 않고 도구 없이 답을 받습니다.
    answer_request = kit.engine.requests[2]
    assert answer_request.tools == ()
    # 따로 알림을 붙이지 않습니다. 마지막은 되풀이한 호출에 돌려준, 한 일만 답하라는 도구 결과입니다.
    assert answer_request.messages[-1].role is Role.TOOL
    assert "실제로 한 일만" in answer_request.messages[-1].text
    assert result.stop_reason is None
    assert result.answer == "찾았습니다."


async def test_a_sentence_already_said_in_the_turn_is_not_said_again() -> None:
    tools = _EchoTools()
    kit = RunnerKit(
        [
            [
                TextDelta("지금 시각을 알려 드리겠습니다."),
                ToolCallDelta(index=0, id="call_1", name="clock", arguments="{}"),
                Finished(reason=FinishReason.TOOL_CALLS),
            ],
            text_script("지금 시각을 알려드리겠습니다. 21시 14분입니다."),
        ],
        spec=make_spec(tools_bundle="core"),
        tools=tools,
    )

    events, result = await _run(kit, "지금 몇 시야?", spoken=True)

    # 화면과 소리로는 같은 말을 한 번만 내보내고, 기록에는 모델이 한 말을 그대로 남깁니다.
    answers = [event.text for event in events if isinstance(event, AnswerDelta)]
    assert answers == ["지금 시각을 알려 드리겠습니다.", "\n\n21시 14분입니다."]
    assert result.answer.startswith("지금 시각을 알려드리겠습니다.")


async def test_saying_it_is_done_after_saying_it_will_be_done_is_said() -> None:
    tools = _EchoTools()
    kit = RunnerKit(
        [
            [
                TextDelta("카카오톡을 실행하겠습니다."),
                ToolCallDelta(index=0, id="call_1", name="clock", arguments="{}"),
                Finished(reason=FinishReason.TOOL_CALLS),
            ],
            text_script("카카오톡을 실행했습니다."),
        ],
        spec=make_spec(tools_bundle="core"),
        tools=tools,
    )

    events, _ = await _run(kit, "카톡 켜줘", spoken=True)

    # 글자가 거의 같아도 하겠다는 말 뒤의 "했습니다"는 되풀이가 아니라 다 했다는 알림입니다.
    answers = [event.text for event in events if isinstance(event, AnswerDelta)]
    assert answers == ["카카오톡을 실행하겠습니다.", "\n\n카카오톡을 실행했습니다."]


async def test_saying_it_is_done_before_the_tool_runs_is_not_said() -> None:
    tools = _EchoTools()
    kit = RunnerKit(
        [
            [
                TextDelta("메모장에 가나다를 적었습니다. 파일은 바탕 화면에 있습니다."),
                ToolCallDelta(index=0, id="call_1", name="clock", arguments="{}"),
                Finished(reason=FinishReason.TOOL_CALLS),
            ],
            text_script("가나다를 적었습니다."),
        ],
        spec=make_spec(tools_bundle="core"),
        tools=tools,
    )

    events, result = await _run(kit, "가나다라고 적어 줘")

    # 도구를 부르는 응답에서 실행 전에 한 "적었습니다"와 그 뒤의 말은 내보내지도, 기록하지도 않습니다.
    answers = [event.text for event in events if isinstance(event, AnswerDelta)]
    assert answers == ["가나다를 적었습니다."]
    assert "바탕 화면" not in kit.engine.requests[1].messages[-2].text
    assert result.answer == "가나다를 적었습니다."


async def test_its_own_name_as_the_subject_is_said_in_the_first_person() -> None:
    kit = RunnerKit(
        [
            text_script(
                "프라이데이가 곁에 있습니다. 프라이데이는 지금 쉬는 중입니다. 저는 프라이데이입니다."
            )
        ],
        spec=make_spec(tools_bundle="core"),
        tools=_EchoTools(),
    )

    _, result = await _run(kit, "준비됐어?")

    # 문장 첫머리의 "프라이데이가/는"만 바꾸고, 이름을 말하는 문장은 그대로 둡니다.
    assert result.answer == "제가 곁에 있습니다. 저는 지금 쉬는 중입니다. 저는 프라이데이입니다."


async def test_a_word_that_follows_its_own_name_is_not_read_as_a_particle() -> None:
    kit = RunnerKit(
        [text_script("프라이데이 가이드 문서가 곁에 있습니다. 프라이데이 는 지금 쉬는 중입니다.")],
        spec=make_spec(tools_bundle="core"),
        tools=_EchoTools(),
    )

    _, result = await _run(kit, "준비됐어?")

    # "가이드"의 "가", 띄어 쓴 "는"은 이름에 붙은 조사가 아니라서 바꾸지 않습니다("제가 이드 문서"가 되지 않게).
    assert (
        result.answer == "프라이데이 가이드 문서가 곁에 있습니다. 프라이데이 는 지금 쉬는 중입니다."
    )


async def test_a_preface_like_in_conclusion_is_dropped() -> None:
    kit = RunnerKit(
        [text_script("결론적으로, 현재 화면 밝기는 100%입니다. 요약하면 밝습니다.")],
        spec=make_spec(tools_bundle="core"),
        tools=_EchoTools(),
    )

    _, result = await _run(kit, "밝기 몇이야?")

    # '결론을 먼저 적는다'는 규칙을 말머리로 따라 적은 "결론적으로,"는 뗍니다.
    assert result.answer == "현재 화면 밝기는 100%입니다. 밝습니다."


async def test_an_answer_that_opens_by_calling_its_own_name_drops_it() -> None:
    kit = RunnerKit(
        [text_script("프라이데이, 검색이 막혀 확인하지 못했습니다.")],
        spec=make_spec(tools_bundle="core"),
        tools=_EchoTools(),
    )

    _, result = await _run(kit, "날씨 알려줘")

    assert result.answer == "검색이 막혀 확인하지 못했습니다."


async def test_a_typed_request_does_not_show_the_promise_made_before_a_tool_call() -> None:
    tools = _EchoTools()
    kit = RunnerKit(
        [
            [
                TextDelta("계산기를 열겠습니다."),
                ToolCallDelta(index=0, id="call_1", name="clock", arguments="{}"),
                Finished(reason=FinishReason.TOOL_CALLS),
            ],
            text_script("계산기를 열겠습니다.계산기를 열었습니다."),
        ],
        spec=make_spec(tools_bundle="core"),
        tools=tools,
    )

    events, result = await _run(kit, "계산기 열어 줘")

    # 글로 시킨 요청은 결과만 보입니다. 붙어 나온 두 문장은 떼어, 하겠다는 말은 빼고 한 일만 남깁니다.
    answers = [event.text for event in events if isinstance(event, AnswerDelta)]
    assert answers == ["계산기를 열었습니다."]
    assert result.new_messages[1].plain_text == ""


async def test_a_typed_promise_is_shown_when_the_answer_goes_on_without_a_tool() -> None:
    kit = RunnerKit(
        # 둘째 대본은 하겠다는 말을 보고 따로 부르는 도구 실행 단계의 것입니다(도구를 고르지 않음).
        [
            text_script("설명해 드리겠습니다. ", "고양이는 낮에 오래 잡니다."),
            [Finished(reason=FinishReason.STOP)],
        ],
        spec=make_spec(tools_bundle="core"),
        tools=_EchoTools(),
    )

    events, _ = await _run(kit, "고양이에 대해 알려 줘")

    answers = [event.text for event in events if isinstance(event, AnswerDelta)]
    assert answers == ["설명해 드리겠습니다. ", "고양이는 낮에 오래 잡니다."]


async def test_markdown_marks_tool_names_and_the_closing_offer_are_taken_out_of_the_answer() -> (
    None
):
    kit = RunnerKit(
        [
            text_script(
                "**큐비트**를 씁니다. ",
                "다른 지역은 `clock_tool` 도구로 봅니다. ",
                "더 자세한 내용이 필요하시면 요청하십시오.",
            )
        ],
        spec=make_spec(tools_bundle="core"),
        tools=_EchoTools(name="clock_tool"),
    )

    _, result = await _run(kit, "양자 컴퓨터가 뭐야?")

    assert result.answer == "큐비트를 씁니다. 다른 지역은 그 기능로 봅니다. "


async def test_markdown_is_kept_when_the_user_asks_for_it() -> None:
    kit = RunnerKit([text_script("**굵게** 적었습니다.")])

    _, result = await _run(kit, "마크다운으로 굵게 적어 줘")

    assert result.answer == "**굵게** 적었습니다."


async def test_a_turn_that_says_nothing_answers_with_a_set_sentence() -> None:
    kit = RunnerKit([[Finished(reason=FinishReason.STOP)]])

    events, result = await _run(kit, "ㅋㅋㅋ")

    answers = [event.text for event in events if isinstance(event, AnswerDelta)]
    assert answers == ["잘 알아듣지 못했습니다. 무엇을 도와 드릴까요?"]
    assert result.answer == "잘 알아듣지 못했습니다. 무엇을 도와 드릴까요?"
    assert result.new_messages[-1].plain_text == result.answer


async def test_naming_a_harness_block_does_not_swallow_the_rest_of_the_answer() -> None:
    kit = RunnerKit(
        [
            text_script(
                "시각과 날짜는 `<situation>` 블록에 적힌 것만 믿습니다. ", "그 밖의 것은 모릅니다."
            )
        ]
    )

    _, result = await _run(kit, "시각은 어디서 알아?")

    # 블록을 베낀 것이 아니라 이름만 말했으므로 뒤의 문장까지 그대로 나옵니다.
    assert (
        result.answer == "시각과 날짜는 situation 블록에 적힌 것만 믿습니다. 그 밖의 것은 모릅니다."
    )
