"""
@file assembler.py
@description 컨텍스트(HRN-CTX-01) — 구역별 예산에 맞춰 모델에 보낼 메시지를 조립합니다.
@module harness.context.assembler

구역은 바뀌지 않는 것부터 놓습니다: 시스템 지시문, 도구 정의, 사용자 정보와 장기 기억 요약,
대화 요약, 최근 대화, 이번 입력. 앞부분이 턴마다 같아야 엔진이 계산을 재사용합니다.
최근 대화가 예산을 넘으면 오래된 턴부터 통째로 뺍니다(턴 중간을 자르지 않음).

긴 도구 결과(읽은 웹 페이지, 문서) 때문에 넘칠 때는 턴을 빼거나 실패하기 전에 그 결과부터 줄입니다.
지난 턴은 도구 결과의 앞부분만 남기면 들어갈 때 그렇게 넣고, 이번 턴은 방금 받은 결과만 온전히 두고
그 앞의 결과를 오래된 것부터 줄입니다. 저장된 메시지는 고치지 않고, 모델에 보내는 모양만 줄입니다.
"""

import json
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime

from harness.context.situation import Situation, format_memories, format_situation
from harness.context.tokens import TokenCounter
from harness.engines.ports import ToolDefinition
from harness.engines.profile import ModelProfile
from harness.messages import (
    BlockKind,
    ImagePart,
    Message,
    MessageMeta,
    Role,
    Source,
    TextPart,
    system_message,
    user_message,
)
from harness.prompts.loader import SystemPrompt
from harness.spec import RunSpec

_SECTION_SEPARATOR = "\n\n"
_USER_SUMMARY_TITLE = "## 사용자 정보와 기억"
_CONVERSATION_SUMMARY_TITLE = "## 지금까지의 대화 요약"
# 메시지마다 역할 표시와 구분 토큰이 붙는 몫.
_MESSAGE_OVERHEAD_TOKENS = 4
# 자리가 모자라 줄인 도구 결과에 남기는 앞부분의 글자 수. 대화를 요약할 때 넘기는 길이와 같습니다.
_SHRUNK_RESULT_CHARACTERS = 600
# 줄인 도구 결과의 끝에 붙이는 표시. 모델이 뒷부분이 없다는 것과 다시 얻는 길을 알게 합니다.
_SHRUNK_RESULT_MARK = (
    "\n…(자리가 모자라 뒷부분을 줄였습니다. 전체가 필요하면 그 도구를 다시 부르세요.)"
)


class ContextOverflowError(Exception):
    """지시문과 이번 입력만으로 컨텍스트가 넘칠 때의 오류. 입력이 너무 긴 경우입니다."""


@dataclass(frozen=True)
class TurnInput:
    """
    이번 턴에 들어온 입력.

    @param text: 사용자의 말. 고치지 않고 그대로 넣습니다. 알림만 전할 때는 빈 글
    @param situation: 상황 정보
    @param source: 출처(음성, 화면 입력, 시스템 알림)
    @param memories: 이번 말로 찾은 기억
    @param events: 시스템 알림(알람 발동, 작업 완료, 승인 결과)
    @param images: 이미지
    @param stt_confidence: 음성 인식 신뢰도
    """

    text: str
    situation: Situation
    source: Source = Source.SCREEN
    memories: Sequence[str] = ()
    events: Sequence[str] = ()
    images: Sequence[ImagePart] = ()
    stt_confidence: float | None = None


@dataclass(frozen=True)
class ConversationState:
    """
    대화의 지금 상태. 백엔드가 DB에서 읽어 넘깁니다.

    @param history: 지난 메시지(오래된 것부터, system 제외)
    @param user_summary: 사용자 정보와 장기 기억 요약
    @param conversation_summary: 대화 요약(컨텍스트에서 밀려난 앞부분)
    """

    history: Sequence[Message] = ()
    user_summary: str | None = None
    conversation_summary: str | None = None


@dataclass(frozen=True)
class ZoneUsage:
    """구역별로 실제 쓴 토큰 수(어림값). 실행 기록에 남깁니다."""

    system: int
    tools: int
    memory_summary: int
    conversation_summary: int
    recent: int
    input: int
    turn: int

    @property
    def total(self) -> int:
        """모든 구역의 합."""
        return (
            self.system
            + self.tools
            + self.memory_summary
            + self.conversation_summary
            + self.recent
            + self.input
            + self.turn
        )


@dataclass(frozen=True)
class AssembledContext:
    """
    조립한 결과.

    @param messages: 모델에 보낼 메시지(system, 최근 대화, 이번 입력, 이번 턴의 진행분)
    @param tools: 도구 정의
    @param usage: 구역별 토큰 수
    @param dropped_messages: 예산 때문에 뺀 지난 메시지 수
    @param shrunk_results: 자리가 모자라 앞부분만 남긴 도구 결과의 수
    """

    messages: tuple[Message, ...]
    tools: tuple[ToolDefinition, ...]
    usage: ZoneUsage
    dropped_messages: int
    shrunk_results: int = 0


def shrink_tool_result(message: Message) -> Message:
    """
    긴 도구 결과를 앞부분만 남긴 메시지로 바꿉니다. 이미 짧거나 도구 결과가 아니면 그대로 돌려줍니다.

    출처와 신뢰 표시는 그대로 두므로, 밖에서 읽어 온 글은 줄인 뒤에도 믿지 않는 자료로 넘어갑니다.

    @param message: 지난 메시지
    @returns: 줄인 메시지. 줄일 것이 없으면 받은 메시지 그대로
    """
    if message.role is not Role.TOOL:
        return message
    text = message.plain_text
    if len(text) <= _SHRUNK_RESULT_CHARACTERS + len(_SHRUNK_RESULT_MARK):
        return message
    shrunk = f"{text[:_SHRUNK_RESULT_CHARACTERS].rstrip()}{_SHRUNK_RESULT_MARK}"
    # 엔진이 알려 준 토큰 수는 줄이기 전의 값이므로 지우고, 줄인 글로 다시 어림하게 합니다.
    meta = message.meta.model_copy(update={"token_count": None})
    return message.model_copy(update={"parts": (TextPart(text=shrunk),), "meta": meta})


def group_turns(history: Sequence[Message]) -> list[list[Message]]:
    """지난 메시지를 턴으로 묶습니다. user 메시지가 올 때마다 새 턴입니다."""
    turns: list[list[Message]] = []
    for message in history:
        if message.role is Role.USER or not turns:
            turns.append([message])
            continue
        turns[-1].append(message)
    return turns


class ContextAssembler:
    """
    컨텍스트 조립기. 자리 하나의 실행 명세와 프로필에 묶여 있습니다.

    @param spec: 자리별 실행 명세(구역 예산)
    @param profile: 모델 프로필(운영 컨텍스트 길이, 이미지 토큰)
    @param system_prompt: 지시문 조각을 이은 글
    @param counter: 토큰 계산기
    """

    def __init__(
        self,
        *,
        spec: RunSpec,
        profile: ModelProfile,
        system_prompt: SystemPrompt,
        counter: TokenCounter,
    ) -> None:
        self._spec = spec
        self._profile = profile
        self._system_prompt = system_prompt
        self._counter = counter

    def recent_capacity(self) -> int:
        """
        최근 대화에 쓸 수 있는 토큰 수의 어림값. 대화를 언제 압축할지 정할 때 씁니다.

        @returns 최근 대화 예산과, 다른 구역의 예산을 뺀 운영 컨텍스트의 남는 자리 가운데 작은 쪽
        """
        budget = self._spec.context
        reserved = budget.total - budget.recent
        room = self._profile.context.operating - reserved
        return max(min(budget.recent, room), 0)

    def message_tokens(self, message: Message) -> int:
        """
        메시지 하나의 토큰 수. 조립할 때 쓰는 셈과 같습니다.

        @param message: 셀 메시지
        """
        return self._message_tokens(message)

    def _message_tokens(self, message: Message) -> int:
        """메시지 하나의 토큰 수. 엔진이 알려 준 값이 있으면 그 값을 씁니다."""
        if message.meta.token_count is not None:
            return message.meta.token_count + _MESSAGE_OVERHEAD_TOKENS

        tokens = self._counter.count(message.text)
        for call in message.tool_calls:
            arguments = json.dumps(call.arguments, ensure_ascii=False)
            tokens += self._counter.count(f"{call.name} {arguments}")
        tokens += len(message.images) * self._profile.image.tokens_per_image
        return tokens + _MESSAGE_OVERHEAD_TOKENS

    def _fit_lines(self, text: str, budget: int) -> str:
        """글이 예산을 넘으면 뒤의 줄부터 덜어 냅니다."""
        lines = text.strip().splitlines()
        while lines and self._counter.count("\n".join(lines)) > budget:
            lines.pop()
        return "\n".join(lines)

    def _memory_block(self, memories: Sequence[str]) -> TextPart | None:
        """기억 블록을 만듭니다. 건수와 토큰 수가 명세의 한도를 넘지 않게 뒤에서부터 덜어 냅니다."""
        settings = self._spec.memory
        selected = list(memories[: settings.max_items])
        while selected and self._counter.count(format_memories(selected)) > settings.max_tokens:
            selected.pop()
        if not selected:
            return None
        return TextPart(text=format_memories(selected), block=BlockKind.MEMORY)

    def build_input_message(
        self, turn_input: TurnInput, *, turn_index: int, created_at: datetime
    ) -> Message:
        """
        이번 입력을 user 메시지로 만듭니다. 블록(상황, 기억, 알림), 이미지, 사용자의 말 순서입니다.

        @param turn_input: 이번 턴에 들어온 입력
        @param turn_index: 대화 안에서의 턴 번호
        @param created_at: 입력을 받은 시각(UTC)
        """
        situation_text = format_situation(turn_input.situation)
        blocks: list[TextPart] = [TextPart(text=situation_text, block=BlockKind.SITUATION)]

        memory_block = self._memory_block(turn_input.memories)
        if memory_block is not None:
            blocks.append(memory_block)

        blocks.extend(TextPart(text=event, block=BlockKind.EVENT) for event in turn_input.events)

        meta = MessageMeta(
            created_at=created_at,
            turn_index=turn_index,
            stt_confidence=turn_input.stt_confidence,
        )
        return user_message(
            turn_input.text,
            source=turn_input.source,
            blocks=tuple(blocks),
            images=tuple(turn_input.images),
            meta=meta,
        )

    def _system_text(self, state: ConversationState) -> tuple[str, int, int, int]:
        """system 메시지의 글과, 지시문·기억 요약·대화 요약의 토큰 수를 만듭니다."""
        budget = self._spec.context
        sections = [self._system_prompt.text]
        prompt_tokens = self._counter.count(self._system_prompt.text)
        memory_tokens = 0
        summary_tokens = 0

        # 사용자 정보와 장기 기억 요약: 자주 바뀌지 않아 지시문 바로 뒤에 둡니다.
        if state.user_summary:
            fitted = self._fit_lines(state.user_summary, budget.memory_summary)
            if fitted:
                sections.append(f"{_USER_SUMMARY_TITLE}\n{fitted}")
                memory_tokens = self._counter.count(fitted)

        # 대화 요약: 압축할 때만 바뀝니다.
        if state.conversation_summary:
            fitted = self._fit_lines(state.conversation_summary, budget.conversation_summary)
            if fitted:
                sections.append(f"{_CONVERSATION_SUMMARY_TITLE}\n{fitted}")
                summary_tokens = self._counter.count(fitted)

        return _SECTION_SEPARATOR.join(sections), prompt_tokens, memory_tokens, summary_tokens

    def assemble(
        self,
        state: ConversationState,
        input_message: Message,
        *,
        tools: Sequence[ToolDefinition] = (),
        turn_messages: Sequence[Message] = (),
    ) -> AssembledContext:
        """
        모델에 보낼 메시지를 조립합니다.

        @param state: 대화의 지금 상태
        @param input_message: 이번 입력(`build_input_message`로 만든 것)
        @param tools: 도구 정의. 순서를 바꾸지 않습니다.
        @param turn_messages: 이번 턴에서 이미 오간 메시지(모델의 도구 호출과 도구 결과)
        """
        budget = self._spec.context
        system_text, prompt_tokens, memory_tokens, summary_tokens = self._system_text(state)

        # 고정된 몫: 지시문, 도구 정의, 이번 입력, 이번 턴의 진행분.
        tool_schemas = [tool.model_dump() for tool in tools]
        tools_tokens = (
            self._counter.count(json.dumps(tool_schemas, ensure_ascii=False)) if tools else 0
        )
        input_tokens = self._message_tokens(input_message)
        system_tokens = prompt_tokens + memory_tokens + summary_tokens + _MESSAGE_OVERHEAD_TOKENS

        # 이번 턴의 진행분: 넘치면 방금 받은 결과만 온전히 두고 그 앞의 도구 결과를 오래된 것부터 줄입니다.
        # 그래도 넘치면 입력이 너무 긴 것입니다.
        input_overflow = max(0, input_tokens - budget.input)
        turn_room = (
            self._profile.context.operating
            - budget.answer
            - (system_tokens + tools_tokens + input_tokens)
        )
        turn_messages, turn_tokens, shrunk_in_turn = self._fit_turn(turn_messages, turn_room)
        room = turn_room - turn_tokens
        if room < 0:
            raise ContextOverflowError(
                "지시문과 이번 입력이 운영 컨텍스트를 넘습니다. 입력을 줄여야 합니다."
            )
        # 최근 대화에 쓸 수 있는 몫: 구역 예산과, 운영 컨텍스트에서 남는 자리 가운데 작은 쪽.
        # 이번 입력이 제 예산을 넘으면 넘는 만큼 최근 대화 예산에서 씁니다.
        recent_budget = min(budget.recent - input_overflow, room)

        # 최근 대화: 새 턴부터 거꾸로 담습니다. 넘치는 턴은 도구 결과의 앞부분만 남겨 다시 견주고,
        # 그래도 넘치면 그 턴과 그보다 오래된 턴은 통째로 뺍니다.
        kept_turns: list[Sequence[Message]] = []
        recent_tokens = 0
        shrunk_in_history = 0
        for turn in reversed(group_turns(state.history)):
            fitted: Sequence[Message] = turn
            turn_cost = sum(self._message_tokens(message) for message in fitted)
            if recent_tokens + turn_cost > recent_budget:
                fitted = [shrink_tool_result(message) for message in turn]
                turn_cost = sum(self._message_tokens(message) for message in fitted)
                if recent_tokens + turn_cost > recent_budget:
                    break
                shrunk_in_history += sum(
                    1 for before, after in zip(turn, fitted, strict=True) if before is not after
                )
            kept_turns.append(fitted)
            recent_tokens += turn_cost
        kept_turns.reverse()
        recent = [message for turn in kept_turns for message in turn]

        messages = (system_message(system_text), *recent, input_message, *turn_messages)
        usage = ZoneUsage(
            system=prompt_tokens + _MESSAGE_OVERHEAD_TOKENS,
            tools=tools_tokens,
            memory_summary=memory_tokens,
            conversation_summary=summary_tokens,
            recent=recent_tokens,
            input=input_tokens,
            turn=turn_tokens,
        )
        return AssembledContext(
            messages=messages,
            tools=tuple(tools),
            usage=usage,
            dropped_messages=len(state.history) - len(recent),
            shrunk_results=shrunk_in_turn + shrunk_in_history,
        )

    def _fit_turn(
        self, turn_messages: Sequence[Message], room: int
    ) -> tuple[Sequence[Message], int, int]:
        """
        이번 턴의 진행분이 자리를 넘으면, 방금 받은 결과보다 앞선 도구 결과를 오래된 것부터 줄입니다.

        모델이 지금 읽어야 하는 것은 마지막 도구 호출의 결과이므로 그것은 줄이지 않습니다. 앞선 결과는
        이미 읽고 다음 호출을 정한 것이라 앞부분만 남겨도 이어 갈 수 있습니다. 넘치지 않으면 아무것도
        줄이지 않고, 들어갈 만큼만 줄입니다(늘 오래된 것부터라 앞부분이 호출마다 같습니다).

        @param turn_messages: 이번 턴에서 이미 오간 메시지
        @param room: 이번 턴의 진행분에 쓸 수 있는 토큰 수
        @returns: (모델에 보낼 진행분, 그 토큰 수, 줄인 도구 결과의 수)
        """
        costs = [self._message_tokens(message) for message in turn_messages]
        total = sum(costs)
        if total <= room:
            return turn_messages, total, 0

        # 마지막으로 도구를 부른 assistant 메시지의 자리. 그 뒤의 결과는 방금 받은 것입니다.
        last_call_index = -1
        for index, message in enumerate(turn_messages):
            if message.role is Role.ASSISTANT and message.tool_calls:
                last_call_index = index

        fitted = list(turn_messages)
        shrunk_count = 0
        for index in range(max(last_call_index, 0)):
            if total <= room:
                break
            shrunk = shrink_tool_result(fitted[index])
            if shrunk is fitted[index]:
                continue
            new_cost = self._message_tokens(shrunk)
            total += new_cost - costs[index]
            fitted[index] = shrunk
            shrunk_count += 1
        return fitted, total, shrunk_count
