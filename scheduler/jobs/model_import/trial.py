"""
@file trial.py
@description 모델 가져오기(SCH-JOBS) — 시험 삼아 올린 모델에 한국어 대화, 입력 형태, 도구 호출을 시험합니다.
@module scheduler.jobs.model_import.trial

대화 서비스와 같은 엔진 어댑터와 입력 변환을 거쳐 보내므로, 여기서 통과한 모델은 자리에 넣었을 때도
같은 모양의 입력을 받습니다. 도구 호출은 실패해도 가져오기를 멈추지 않고 결과만 적습니다.
"""

import contextlib
import re
import time
from collections.abc import AsyncIterator, Callable
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass
from typing import Protocol

from harness.engines.errors import EngineError, EngineResponseError
from harness.engines.llama_cpp import LlamaCppEngine
from harness.engines.openai_compatible import create_engine_client
from harness.engines.ports import (
    ChatEngine,
    ChatRequest,
    Finished,
    TextDelta,
    ToolCallDelta,
    ToolDefinition,
)
from harness.engines.profile import GenerationDefaults, ModelProfile
from harness.messages import Message, assistant_message, system_message, user_message
from harness.parsing.language_check import is_clean
from shared.config.settings import EngineLinkSettings

_HANGUL = re.compile(r"[가-힣]")
_TRIAL_MAX_TOKENS = 128
_TRIAL_TOOL = ToolDefinition(name="get_current_time", description="지금 시각을 알려 줍니다.")

_SYSTEM_TEXT = "당신은 한국어로만 답하는 비서입니다. 짧게 답합니다."
_GREETING_TEXT = "안녕하세요. 자기소개를 한 문장으로 해 주세요."
_FOLLOW_UP_ANSWER = "안녕하세요. 저는 한국어로 돕는 비서입니다."
_FOLLOW_UP_TEXT = "고마워요. 오늘 할 일을 정리하는 방법을 한 문장으로 알려 주세요."
_TOOL_TEXT = "지금 몇 시인지 도구로 확인해 주세요."


class TrialCheckError(Exception):
    """
    시험에서 떨어졌을 때의 오류.

    @param code: 떨어진 이유의 부호
    """

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


@dataclass(frozen=True)
class TrialReport:
    """
    시험의 결과.

    @param korean_chat: 한국어로 답했는지
    @param input_shape: 여러 차례 주고받은 입력을 받아 답했는지
    @param tool_call: 도구를 불렀는지. 프로필이 도구를 쓰지 않으면 None
    @param tokens_per_second: 초당 생성 토큰 수. 엔진이 토큰 수를 알려 주지 않으면 None
    """

    korean_chat: bool
    input_shape: bool
    tool_call: bool | None
    tokens_per_second: float | None


class ChatTrial(Protocol):
    """시험 삼아 올린 대화 모델을 시험하는 약속."""

    async def run(self, base_url: str, profile: ModelProfile, model_alias: str) -> TrialReport:
        """
        모델을 시험합니다.

        @param base_url: 시험 서버의 주소
        @param profile: 모델에 연결된 프로필
        @param model_alias: 서버에 올린 모델의 별칭
        @returns 시험의 결과
        @raises TrialCheckError 한국어 대화나 입력 형태 시험에서 떨어졌을 때
        """
        ...


EngineFactory = Callable[[str, ModelProfile, str], AbstractAsyncContextManager[ChatEngine]]


@dataclass(frozen=True)
class _Answer:
    """한 번의 호출에서 모은 것."""

    text: str
    tool_names: tuple[str, ...]
    completion_tokens: int | None
    seconds: float


async def _ask(
    engine: ChatEngine,
    messages: list[Message],
    *,
    tools: tuple[ToolDefinition, ...] = (),
    clock: Callable[[], float],
) -> _Answer:
    """엔진에 한 번 묻고 답의 글, 부른 도구, 토큰 수, 걸린 시간을 모읍니다."""
    generation = engine.profile.generation.merged_with(
        GenerationDefaults(max_tokens=_TRIAL_MAX_TOKENS)
    )
    request = ChatRequest(messages=messages, tools=tools, generation=generation)
    text_parts: list[str] = []
    tool_names: list[str] = []
    completion_tokens: int | None = None

    started_at = clock()
    async with contextlib.aclosing(engine.stream_chat(request)) as events:
        async for event in events:
            if isinstance(event, TextDelta):
                text_parts.append(event.text)
            elif isinstance(event, ToolCallDelta) and event.name:
                tool_names.append(event.name)
            elif isinstance(event, Finished) and event.usage is not None:
                completion_tokens = event.usage.completion_tokens

    return _Answer(
        text="".join(text_parts).strip(),
        tool_names=tuple(tool_names),
        completion_tokens=completion_tokens,
        seconds=clock() - started_at,
    )


async def run_chat_trial(
    engine: ChatEngine, *, clock: Callable[[], float] = time.monotonic
) -> TrialReport:
    """
    엔진 하나에 시험 세 가지를 차례로 합니다.

    @param engine: 시험 서버에 붙은 엔진
    @param clock: 단조 증가 시계
    @returns 시험의 결과
    @raises TrialCheckError 한국어 대화나 입력 형태 시험에서 떨어졌을 때
    """
    system = system_message(_SYSTEM_TEXT)
    greeting = user_message(_GREETING_TEXT)

    # 1) 한국어 대화: 답이 있고, 한글이 들어 있으며, 다른 나라 글자가 섞이지 않아야 합니다.
    try:
        first = await _ask(engine, [system, greeting], clock=clock)
    except EngineError as error:
        raise TrialCheckError("trial_engine_error") from error
    if not first.text:
        raise TrialCheckError("trial_no_answer")
    if not _HANGUL.search(first.text) or not is_clean(first.text):
        raise TrialCheckError("trial_korean_failed")

    tokens_per_second: float | None = None
    if first.completion_tokens and first.seconds > 0:
        tokens_per_second = round(first.completion_tokens / first.seconds, 1)

    # 2) 입력 형태: system, 지난 대화, 이번 입력이 섞인 요청을 템플릿이 받아야 합니다.
    history = [
        system,
        greeting,
        assistant_message(_FOLLOW_UP_ANSWER),
        user_message(_FOLLOW_UP_TEXT),
    ]
    try:
        second = await _ask(engine, history, clock=clock)
    except EngineResponseError as error:
        raise TrialCheckError("trial_input_rejected") from error
    except EngineError as error:
        raise TrialCheckError("trial_engine_error") from error
    if not second.text:
        raise TrialCheckError("trial_input_rejected")

    # 3) 도구 호출: 프로필이 도구를 쓸 때만 해 보고, 실패해도 결과만 적습니다.
    tool_call: bool | None = None
    if engine.profile.supports_tools:
        try:
            third = await _ask(
                engine, [system, user_message(_TOOL_TEXT)], tools=(_TRIAL_TOOL,), clock=clock
            )
            tool_call = _TRIAL_TOOL.name in third.tool_names
        except EngineError:
            tool_call = False

    return TrialReport(
        korean_chat=True, input_shape=True, tool_call=tool_call, tokens_per_second=tokens_per_second
    )


class EngineChatTrial(ChatTrial):
    """
    llama.cpp 서버에 붙어 시험하는 구현.

    @param link: 추론 서버로 가는 연결의 제한 시간(IF-06)
    @param engine_factory: 엔진을 만드는 함수. 시험할 때 바꿔 끼웁니다.
    @param clock: 단조 증가 시계
    """

    def __init__(
        self,
        link: EngineLinkSettings,
        *,
        engine_factory: EngineFactory | None = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._link = link
        self._engine_factory = engine_factory if engine_factory is not None else self._open_engine
        self._clock = clock

    @contextlib.asynccontextmanager
    async def _open_engine(
        self, base_url: str, profile: ModelProfile, model_alias: str
    ) -> AsyncIterator[ChatEngine]:
        """시험 서버로 가는 엔진을 만들고, 다 쓰면 연결을 닫습니다."""
        client = create_engine_client(
            base_url,
            connect_timeout_seconds=self._link.connect_timeout_seconds,
            read_timeout_seconds=self._link.read_timeout_seconds,
        )
        try:
            yield LlamaCppEngine(client=client, profile=profile, model=model_alias)
        finally:
            await client.aclose()

    async def run(self, base_url: str, profile: ModelProfile, model_alias: str) -> TrialReport:
        async with self._engine_factory(base_url, profile, model_alias) as engine:
            return await run_chat_trial(engine, clock=self._clock)
