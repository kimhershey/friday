"""
@file test_compressor.py
@description 오래된 턴을 어디까지 접을지 정하는 셈과, 접을 턴을 요약시키는 요청을 확인합니다.
@module harness.tests.test_compressor
"""

from harness.context.compressor import ConversationSummarizer, plan_fold, render_transcript
from harness.engines.errors import EngineUnavailableError
from harness.engines.scripted import ScriptedEngine, text_script
from harness.messages import (
    BlockKind,
    Message,
    Role,
    TextPart,
    ToolCall,
    assistant_message,
    tool_message,
    user_message,
)
from harness.tests.support import make_profile

_PROMPT = "대화를 요약합니다."


def _turns(count: int) -> list[Message]:
    """질문과 답이 한 쌍인 턴을 여러 개 만듭니다."""
    history: list[Message] = []
    for index in range(count):
        history.append(user_message(f"질문 {index}"))
        history.append(assistant_message(f"답 {index}"))
    return history


def _ten(_message: Message) -> int:
    """메시지마다 10토큰으로 셉니다. 턴 하나는 20토큰입니다."""
    return 10


def test_nothing_is_folded_while_history_fits() -> None:
    assert plan_fold(_turns(5), count=_ten, capacity=100, keep_ratio=0.5) is None


def test_oldest_turns_are_folded_down_to_the_keep_share() -> None:
    history = _turns(6)

    plan = plan_fold(history, count=_ten, capacity=100, keep_ratio=0.5)

    # 120토큰이 100을 넘었으므로, 새 턴부터 50토큰 안에 드는 두 턴만 남기고 네 턴을 접습니다.
    assert plan is not None
    assert plan.turn_count == 4
    assert plan.messages == tuple(history[:8])


def test_newest_turn_is_kept_even_when_it_alone_exceeds_the_share() -> None:
    history = _turns(2)

    plan = plan_fold(history, count=lambda _message: 40, capacity=100, keep_ratio=0.5)

    assert plan is not None
    assert plan.turn_count == 1
    assert plan.messages == tuple(history[:2])


def test_single_oversized_turn_is_not_folded() -> None:
    assert plan_fold(_turns(1), count=lambda _message: 80, capacity=100, keep_ratio=0.5) is None


def test_transcript_keeps_words_and_drops_harness_blocks() -> None:
    situation = TextPart(text="지금 12시", block=BlockKind.SITUATION)
    call = ToolCall(id="call_1", name="get_current_time", arguments={})
    messages = [
        user_message("몇 시야?", blocks=(situation,)),
        assistant_message("", tool_calls=(call,)),
        tool_message("call_1", "12:14 " + "가" * 1000),
        assistant_message("12시 14분입니다."),
    ]

    transcript = render_transcript(messages)

    lines = transcript.splitlines()
    assert lines[0] == "사용자: 몇 시야?"
    assert lines[1] == "도구 호출: get_current_time"
    assert lines[2].startswith("도구 결과: 12:14 ")
    assert len(lines[2]) < 700
    assert lines[3] == "프라이데이: 12시 14분입니다."
    assert "지금 12시" not in transcript


async def test_summarizer_sends_previous_summary_and_transcript() -> None:
    engine = ScriptedEngine(make_profile(), [text_script("- 알람을 ", "7시로 맞춤")])
    summarizer = ConversationSummarizer(engine=engine, prompt=_PROMPT, max_tokens=500)

    summary = await summarizer.summarize("- 이름은 태훈", _turns(1))

    assert summary == "- 알람을 7시로 맞춤"
    request = engine.requests[0]
    assert [message.role for message in request.messages] == [Role.SYSTEM, Role.USER]
    assert request.messages[0].text == _PROMPT
    body = request.messages[1].text
    assert body.index("## 이전 요약\n- 이름은 태훈") < body.index(
        "## 새로 요약할 대화\n사용자: 질문 0"
    )
    assert request.generation.max_tokens == 500
    assert request.tools == ()


async def test_summarizer_marks_missing_previous_summary() -> None:
    engine = ScriptedEngine(make_profile(), [text_script("- 요약")])
    summarizer = ConversationSummarizer(engine=engine, prompt=_PROMPT, max_tokens=500)

    await summarizer.summarize(None, _turns(1))

    assert "## 이전 요약\n(없음)" in engine.requests[0].messages[1].text


async def test_summarizer_returns_none_on_engine_failure_or_empty_answer() -> None:
    failing = ScriptedEngine(make_profile(), [EngineUnavailableError("연결 실패")])
    empty = ScriptedEngine(make_profile(), [text_script("  ")])

    assert await _summarize(failing) is None
    assert await _summarize(empty) is None


async def test_summarizer_skips_the_engine_when_there_is_nothing_to_fold() -> None:
    engine = ScriptedEngine(make_profile(), [])
    summarizer = ConversationSummarizer(engine=engine, prompt=_PROMPT, max_tokens=500)

    assert await summarizer.summarize("- 이전", [assistant_message("")]) is None
    assert engine.requests == []


async def _summarize(engine: ScriptedEngine) -> str | None:
    summarizer = ConversationSummarizer(engine=engine, prompt=_PROMPT, max_tokens=500)
    return await summarizer.summarize(None, _turns(1))
