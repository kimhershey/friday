"""
@file compressor.py
@description 컨텍스트(HRN-CTX-02) — 최근 대화가 예산을 넘으면 오래된 턴을 요약으로 접습니다.
@module harness.context.compressor

두 가지를 합니다. 어느 턴까지 접을지 정하고(`plan_fold`), 접을 턴을 모델에게 요약시킵니다
(`ConversationSummarizer`). 요약은 답을 다 보낸 뒤에 만들고, 다음 턴부터 system 메시지의
"지금까지의 대화 요약" 구역에 들어갑니다. 한 번에 넉넉히 접어, 요약이 턴마다 바뀌지 않게 합니다.
"""

from collections.abc import Callable, Sequence
from contextlib import aclosing
from dataclasses import dataclass

from harness.context.assembler import group_turns
from harness.engines.errors import EngineError
from harness.engines.ports import ChatEngine, ChatRequest, TextDelta
from harness.engines.profile import GenerationDefaults
from harness.messages import Message, Role, system_message, user_message

_PREVIOUS_TITLE = "## 이전 요약"
_NO_PREVIOUS = "(없음)"
_TRANSCRIPT_TITLE = "## 새로 요약할 대화"
_USER_LABEL = "사용자"
_ASSISTANT_LABEL = "프라이데이"
_TOOL_LABEL = "도구 결과"
_TOOL_CALL_LABEL = "도구 호출"

# 도구 결과는 길 수 있어 앞부분만 요약에 넘깁니다.
_TOOL_RESULT_CHARACTERS = 600
# 요약은 지어내지 않아야 하므로 낮은 온도로 만듭니다.
_SUMMARY_TEMPERATURE = 0.2


@dataclass(frozen=True)
class FoldPlan:
    """
    접을 범위.

    @param messages: 요약으로 접을 메시지(오래된 것부터, 턴 단위)
    @param turn_count: 접을 턴의 수
    """

    messages: tuple[Message, ...]
    turn_count: int


def plan_fold(
    history: Sequence[Message],
    *,
    count: Callable[[Message], int],
    capacity: int,
    keep_ratio: float,
) -> FoldPlan | None:
    """
    지난 대화가 최근 대화의 자리를 넘으면, 오래된 턴 가운데 어디까지 접을지 정합니다.

    @param history: 아직 요약에 들어가지 않은 지난 메시지(오래된 것부터)
    @param count: 메시지 하나의 토큰 수를 세는 함수
    @param capacity: 최근 대화에 쓸 수 있는 토큰 수
    @param keep_ratio: 접은 뒤 남기는 몫(capacity에 대한 비율)
    @returns 접을 범위. 아직 자리가 남았거나 접을 턴이 없으면 None
    """
    turns = group_turns(history)
    costs = [sum(count(message) for message in turn) for turn in turns]
    if sum(costs) <= capacity:
        return None

    # 새 턴부터 거꾸로 남길 몫을 채웁니다. 가장 새 턴은 몫을 넘더라도 남깁니다.
    keep_budget = int(capacity * keep_ratio)
    kept_tokens = 0
    keep_from = len(turns)
    for index in range(len(turns) - 1, -1, -1):
        is_newest = index == len(turns) - 1
        if not is_newest and kept_tokens + costs[index] > keep_budget:
            break
        kept_tokens += costs[index]
        keep_from = index

    if keep_from == 0:
        return None
    folded = tuple(message for turn in turns[:keep_from] for message in turn)
    return FoldPlan(messages=folded, turn_count=keep_from)


def render_transcript(messages: Sequence[Message]) -> str:
    """
    메시지를 요약 모델이 읽을 글로 옮깁니다. 하네스가 붙인 블록은 빼고 말만 적습니다.

    @param messages: 옮길 메시지(오래된 것부터)
    """
    lines: list[str] = []
    for message in messages:
        if message.role is Role.USER:
            text = message.plain_text.strip()
            if text:
                lines.append(f"{_USER_LABEL}: {text}")
        elif message.role is Role.ASSISTANT:
            text = message.plain_text.strip()
            if text:
                lines.append(f"{_ASSISTANT_LABEL}: {text}")
            for call in message.tool_calls:
                lines.append(f"{_TOOL_CALL_LABEL}: {call.name}")
        elif message.role is Role.TOOL:
            text = message.text.strip()[:_TOOL_RESULT_CHARACTERS]
            if text:
                lines.append(f"{_TOOL_LABEL}: {text}")
    return "\n".join(lines)


class ConversationSummarizer:
    """
    오래된 턴을 요약으로 접는 요약기.

    @param engine: 요약에 쓸 추론 엔진
    @param prompt: 요약 지시문(조각 `conversation_summary`)
    @param max_tokens: 요약의 최대 토큰 수(컨텍스트의 대화 요약 예산)
    """

    def __init__(self, *, engine: ChatEngine, prompt: str, max_tokens: int) -> None:
        self._engine = engine
        self._prompt = prompt
        self._max_tokens = max_tokens

    async def summarize(self, previous: str | None, messages: Sequence[Message]) -> str | None:
        """
        이전 요약과 새로 접을 메시지를 합쳐 새 요약을 만듭니다.

        @param previous: 이전 요약. 없으면 None
        @param messages: 새로 접을 메시지
        @returns 새 요약. 접을 말이 없거나 엔진이 실패했거나 빈 답이면 None(이전 요약을 그대로 둡니다)
        """
        transcript = render_transcript(messages)
        if not transcript:
            return None

        # 요약할 자료를 한 메시지에 담아 보냅니다.
        body = "\n\n".join(
            [
                f"{_PREVIOUS_TITLE}\n{previous.strip() if previous else _NO_PREVIOUS}",
                f"{_TRANSCRIPT_TITLE}\n{transcript}",
            ]
        )
        generation = self._engine.profile.generation.merged_with(
            GenerationDefaults(temperature=_SUMMARY_TEMPERATURE, max_tokens=self._max_tokens)
        )
        request = ChatRequest(
            messages=(system_message(self._prompt), user_message(body)), generation=generation
        )

        # 답의 글 조각만 모읍니다. 추론 내용은 요약에 넣지 않습니다.
        parts: list[str] = []
        try:
            async with aclosing(self._engine.stream_chat(request)) as stream:
                async for event in stream:
                    if isinstance(event, TextDelta):
                        parts.append(event.text)
        except EngineError:
            return None

        summary = "".join(parts).strip()
        return summary or None
