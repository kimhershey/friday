"""
@file test_model_trial.py
@description 시험 적재한 모델의 한국어 대화, 입력 형태, 도구 호출 시험이 붙고 떨어지는 경우를 확인합니다.
@module scheduler.tests.test_model_trial
"""

import contextlib
from collections.abc import AsyncIterator

import pytest

from harness.engines.errors import EngineResponseError, EngineUnavailableError
from harness.engines.ports import (
    ChatEngine,
    EngineEvent,
    Finished,
    FinishReason,
    ReasoningDelta,
    TextDelta,
    ToolCallDelta,
    Usage,
)
from harness.engines.profile import ModelProfile
from harness.engines.profile_loader import load_profile
from harness.engines.scripted import Script, ScriptedEngine, text_script
from harness.messages import Role
from scheduler.jobs.model_import.trial import EngineChatTrial, TrialCheckError, run_chat_trial
from scheduler.tests.fakes import ManualClock
from shared.config.settings import EngineLinkSettings

_KOREAN = text_script("안녕하세요. ", "저는 프라이데이입니다.")
_FOLLOW_UP = text_script("할 일을 중요한 순서로 적어 보세요.")
_TOOL_CALL: list[EngineEvent] = [
    ToolCallDelta(index=0, id="call_1", name="get_current_time", arguments="{}"),
    Finished(reason=FinishReason.TOOL_CALLS),
]


def _engine(scripts: list[Script], *, profile_id: str = "default") -> ScriptedEngine:
    return ScriptedEngine(load_profile(profile_id), scripts)


async def test_korean_model_passes_without_tool_check_on_default_profile() -> None:
    engine = _engine([_KOREAN, _FOLLOW_UP])

    report = await run_chat_trial(engine)

    assert report.korean_chat is True
    assert report.input_shape is True
    # 기본 프로필은 도구를 쓰지 않으므로 도구 시험을 하지 않습니다.
    assert report.tool_call is None
    assert len(engine.requests) == 2


async def test_second_request_carries_system_history_and_new_input() -> None:
    engine = _engine([_KOREAN, _FOLLOW_UP])

    await run_chat_trial(engine)

    roles = [message.role for message in engine.requests[1].messages]
    assert roles == [Role.SYSTEM, Role.USER, Role.ASSISTANT, Role.USER]


# 생각부터 하는 모델(Gemma 4 등)이 짧은 인사에도 생각에 쓰는 토큰 수의 어림값.
_THINKING_TOKENS = 600


async def test_every_request_leaves_room_for_thinking_before_the_answer() -> None:
    engine = _engine([_KOREAN, _FOLLOW_UP, _TOOL_CALL], profile_id="gemma-4")

    await run_chat_trial(engine)

    # 엔진은 생각과 답을 합쳐 한도를 세므로, 한도가 생각보다 작으면 답을 꺼내기 전에 끊깁니다.
    for request in engine.requests:
        max_tokens = request.generation.max_tokens
        assert max_tokens is not None
        assert max_tokens > _THINKING_TOKENS


async def test_model_that_thinks_before_answering_passes() -> None:
    thinking_first: list[EngineEvent] = [
        ReasoningDelta("인사를 받았으니 한국어로 짧게 소개하자."),
        *_KOREAN,
    ]
    engine = _engine([thinking_first, _FOLLOW_UP, _TOOL_CALL], profile_id="gemma-4")

    report = await run_chat_trial(engine)

    assert report.korean_chat is True
    assert report.input_shape is True


async def test_tokens_per_second_is_measured_from_the_first_answer() -> None:
    clock = ManualClock()

    class _SlowEngine(ScriptedEngine):
        async def stream_chat(self, request):  # type: ignore[no-untyped-def]
            async for event in super().stream_chat(request):
                yield event
            clock.advance(2.0)

    first: list[EngineEvent] = [
        TextDelta("안녕하세요."),
        Finished(reason=FinishReason.STOP, usage=Usage(prompt_tokens=30, completion_tokens=50)),
    ]
    engine = _SlowEngine(load_profile("default"), [first, _FOLLOW_UP])

    report = await run_chat_trial(engine, clock=clock)

    assert report.tokens_per_second == 25.0


async def test_tokens_per_second_is_empty_when_engine_reports_no_usage() -> None:
    report = await run_chat_trial(_engine([_KOREAN, _FOLLOW_UP]))

    assert report.tokens_per_second is None


@pytest.mark.parametrize(
    ("answer", "code"),
    [
        (text_script(""), "trial_no_answer"),
        (text_script("Hello, I am an assistant."), "trial_korean_failed"),
        (text_script("안녕하세요. 我是助手。"), "trial_korean_failed"),
    ],
)
async def test_first_answer_must_be_clean_korean(answer: list[EngineEvent], code: str) -> None:
    with pytest.raises(TrialCheckError) as raised:
        await run_chat_trial(_engine([answer]))

    assert raised.value.code == code


async def test_engine_failure_on_first_request_is_an_engine_error() -> None:
    with pytest.raises(TrialCheckError) as raised:
        await run_chat_trial(_engine([EngineUnavailableError("연결 실패")]))

    assert raised.value.code == "trial_engine_error"


@pytest.mark.parametrize(
    "second",
    [EngineResponseError("템플릿 오류", status_code=400), text_script("")],
)
async def test_rejected_or_empty_second_answer_fails_input_shape(second: Script) -> None:
    with pytest.raises(TrialCheckError) as raised:
        await run_chat_trial(_engine([_KOREAN, second]))

    assert raised.value.code == "trial_input_rejected"


async def test_tool_call_is_tried_when_profile_uses_tools() -> None:
    engine = _engine([_KOREAN, _FOLLOW_UP, _TOOL_CALL], profile_id="gemma-4")

    report = await run_chat_trial(engine)

    assert report.tool_call is True
    assert [tool.name for tool in engine.requests[2].tools] == ["get_current_time"]


@pytest.mark.parametrize(
    "third",
    [text_script("지금은 세 시입니다."), EngineResponseError("도구 오류", status_code=500)],
)
async def test_failed_tool_call_is_recorded_but_does_not_fail_the_trial(third: Script) -> None:
    engine = _engine([_KOREAN, _FOLLOW_UP, third], profile_id="gemma-4")

    report = await run_chat_trial(engine)

    assert report.korean_chat is True
    assert report.tool_call is False


async def test_engine_chat_trial_opens_engine_for_the_trial_server() -> None:
    opened: list[tuple[str, str, str]] = []

    @contextlib.asynccontextmanager
    async def factory(
        base_url: str, profile: ModelProfile, model_alias: str
    ) -> AsyncIterator[ChatEngine]:
        opened.append((base_url, profile.id, model_alias))
        yield ScriptedEngine(profile, [_KOREAN, _FOLLOW_UP])

    trial = EngineChatTrial(EngineLinkSettings(_env_file=None), engine_factory=factory)

    report = await trial.run("http://127.0.0.1:8109", load_profile("default"), "model-1")

    assert report.korean_chat is True
    assert opened == [("http://127.0.0.1:8109", "default", "model-1")]
