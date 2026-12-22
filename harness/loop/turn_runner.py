"""
@file turn_runner.py
@description 실행 루프(HRN-LOOP-01) — 턴 하나를 입력부터 답까지 돌립니다.
@module harness.loop.turn_runner

순서: 컨텍스트 조립 → 모델 호출(스트리밍) → 출력 해석(문장마다 한국어 점검) → 도구 호출이 있으면
실행하고 결과를 넣어 다시 모델 호출 → 끝나면 실행 기록을 남깁니다. 대화 기록의 저장은
부르는 쪽(백엔드)이 `TurnCompleted`에 담긴 메시지로 합니다.

받는 쪽이 반복을 그만두면(취소) 엔진으로 가는 연결을 닫고, 취소로 끝났다는 실행 기록을 남깁니다.
"""

import asyncio
import difflib
import re
from collections.abc import AsyncGenerator, Awaitable, Callable, Sequence
from contextlib import aclosing
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from harness.context.assembler import (
    AssembledContext,
    ContextAssembler,
    ContextOverflowError,
    ConversationState,
)
from harness.engines.errors import (
    EngineError,
    EngineResponseError,
    EngineTimeoutError,
    EngineUnavailableError,
)
from harness.engines.ports import (
    ChatEngine,
    ChatRequest,
    Finished,
    FinishReason,
    ReasoningDelta,
    TextDelta,
    ToolCallDelta,
    ToolDefinition,
    Usage,
)
from harness.engines.profile import GenerationDefaults
from harness.loop.limits import LimitTracker
from harness.loop.modes import ExecutionMode, limits_for
from harness.loop.tools import ToolProvider
from harness.loop.trace import (
    InputRecordSink,
    ModelCallTrace,
    StopReason,
    ToolCallTrace,
    TraceSink,
    TurnInputRecord,
    TurnOutcome,
    TurnTrace,
)
from harness.loop.typed_paths import restore_typed_paths
from harness.messages import (
    BlockKind,
    Message,
    MessageMeta,
    Role,
    Source,
    TextPart,
    ToolCall,
    assistant_message,
    tool_message,
    user_message,
)
from harness.parsing.action_claim import (
    claims_action,
    listed_items,
    promises_action,
    reports_action,
    requested_texts,
    unbacked_items,
    unbacked_texts,
)
from harness.parsing.answer_polish import (
    is_closing_offer,
    unglued,
    without_markdown,
    without_tool_names,
)
from harness.parsing.language_check import Script, allowed_scripts, is_clean, strip_foreign
from harness.parsing.output_parser import ToolCallAccumulator, ToolCallFormatError
from harness.parsing.sentence_splitter import SentenceSplitter
from harness.prompts.loader import SystemPrompt
from harness.spec import RunSpec

# 번역 요청처럼 다른 나라 글자를 허용할지 정할 때 살피는, 바로 앞의 사용자 말 개수.
_LANGUAGE_CONTEXT_USER_TURNS = 2
_MILLISECONDS = 1000

_LANGUAGE_NUDGE = (
    "직전 답에 한국어가 아닌 글자(한자나 다른 나라 글자)가 섞였습니다. "
    "한글과 영어 고유 이름만 써서 처음부터 다시 답하세요."
)
_FORMAT_NUDGE = (
    "직전 도구 호출의 형식이 틀려 실행하지 못했습니다. "
    "도구 이름과 인자를 정해진 형식대로 다시 적으세요."
)
# 추론 서버가 첫 조각을 주기 전에 끊겼을 때, 다시 부르기 전에 기다리는 시간(초).
_ENGINE_RETRY_SECONDS = 0.5
# 다시 부를 만한 서버 오류의 가장 작은 상태 코드. 그 아래(4xx)는 요청이 틀린 것이라 다시 해도 같습니다.
_SERVER_ERROR_STATUS = 500
# 실행 기록에서 끊긴 호출의 끝난 까닭 자리에 적는 값.
_FINISH_ENGINE_ERROR = "engine_error"
# 출력 한도(max_tokens)에 닿아 끊긴 응답에 붙이는 알림. 끊긴 것을 끝난 답으로 다루지 않습니다.
_CUT_ANSWER_NUDGE = (
    "직전 답이 길이 한도에 닿아 중간에 끊겼습니다. 이미 한 말은 되풀이하지 말고, "
    "마지막으로 끝맺은 문장의 다음부터 이어서 쓰세요. 남은 내용은 줄여서 마무리하세요."
)
_CUT_THINKING_NUDGE = (
    "생각이 길어져 길이 한도에 닿는 바람에 답을 쓰지 못했습니다. 생각은 짧게 하고 바로 답하세요."
)
_CUT_CALL_NUDGE = (
    "직전 도구 호출이 길이 한도에 닿아 인자가 중간에 끊겨 실행하지 못했습니다. "
    "인자를 더 짧게 적거나, 긴 내용은 여러 번의 호출로 나누어 다시 부르세요."
)
# 도구 실행 단계에서 '할 일 없음'을 고를 수 있게 함께 주는 도구. 고르면 실행하지 않고 답을 그대로 둡니다.
# 이것이 없으면 엔진이 도구 호출을 강제하므로, 할 일이 없는 요청에도 아무 도구나 부르게 됩니다.
NO_ACTION_TOOL = ToolDefinition(
    name="no_action",
    description=(
        "이번 요청에 실행할 일이 없을 때 부릅니다. "
        "도구 없이 말로 답하면 되는 요청이었거나, 알맞은 도구가 없을 때입니다."
    ),
)
# 이번 턴에 이미 성공한 호출을 또 요청했을 때 실행하는 대신 돌려주는 글. 같은 호출은 실패했을 때만 다시 합니다.
_ALREADY_DONE = (
    "[알림] 이번 요청에서 같은 도구를 같은 인자로 이미 불러 성공했으므로 다시 실행하지 않았습니다. "
    "사용자의 요청 가운데 아직 하지 않은 일이 있으면 같은 호출을 되풀이하지 말고 그 일에 맞는 "
    "다른 도구를 부르세요. 다 했으면 도구로 실제로 한 일만 사용자에게 답하고, "
    "하지 않은 일을 했다고 말하지 마세요."
)
# 앞선 모델 호출이 이미 내보낸 문장과 이만큼 비슷하면 같은 말로 보고 다시 내보내지 않습니다.
_SAME_SENTENCE_RATIO = 0.85
# 이보다 짧은 문장("네.")은 견주지 않습니다.
_MIN_COMPARED_CHARACTERS = 6
# 답에 글로 적은 도구 호출: 문장 전체가 `이름(인자)` 꼴입니다(코드 표시 기호나 끝의 마침표는 봐줍니다).
_WRITTEN_CALL = re.compile(
    r"\s*[`*]*\s*([A-Za-z_][A-Za-z0-9_]*)\s*\((.*)\)\s*[`*]*\s*[.;]?\s*", re.DOTALL
)
# 문장 첫머리에서 자기 이름을 주어로 쓴 꼴("프라이데이가 열었습니다", "프라이데이, 검색이 막혔습니다").
# 시스템 프롬프트가 그러지 말라고 해도 작은 모델은 자주 씁니다. 1인칭으로 바꿔 내보냅니다.
# 답 첫머리의 말머리. 뒤의 쉼표와 빈칸까지 뗍니다.
_PREFACE = re.compile(r"(\s*)(?:결론적으로|결론부터 말씀드리면|요약하면|요약하자면)\s*,?\s*")
# 조사는 이름에 바로 붙고 뒤에 빈칸이 와야 합니다. 그러지 않으면 "프라이데이 가이드 문서"의 "가"까지
# 조사로 읽어 "제가 이드 문서"로 바꿉니다.
_OWN_NAME_SUBJECT = re.compile(r"(\s*)프라이데이(?:(께서|가|는)(?=\s)|\s*(,))\s*")
_FIRST_PERSON = {"께서": "제가 ", "가": "제가 ", "는": "저는 ", ",": ""}
# 사용자가 마크다운으로 적어 달라고 한 요청. 이때는 기호를 지우지 않습니다.
_MARKDOWN_ASKED = re.compile(r"마크다운|markdown", re.IGNORECASE)
# 모델이 아무 말도 내지 않고 도구도 쓰지 않았을 때의 답("ㅋㅋㅋ"에 답 말풍선이 없던 일).
_NOTHING_SAID = "잘 알아듣지 못했습니다. 무엇을 도와 드릴까요?"
_REPEAT_WARNING = (
    "\n\n[알림] 같은 도구 호출이 되풀이되고 있습니다. "
    "같은 호출을 다시 하지 말고, 지금까지의 결과로 답하거나 다른 방법을 쓰세요."
)
# 앞선 도구가 답을 정해 턴을 끝내서 실행하지 않은 호출의 결과. 호출마다 결과가 있어야 다음 턴에 모델이 읽습니다.
_SKIPPED_AFTER_ANSWER = "[알림] 앞선 도구의 결과로 이번 요청을 마쳐 실행하지 않았습니다."


@dataclass(frozen=True)
class TurnRequest:
    """
    턴 하나의 요청.

    @param turn_id: 턴 번호(부르는 쪽이 만든 고유 값)
    @param mode: 실행 모드
    @param input_message: 이번 입력(`ContextAssembler.build_input_message`로 만든 것)
    @param state: 대화의 지금 상태
    @param conversation_id: 대화 번호. 실행 기록에 남깁니다.
    @param reasoning: 깊은 추론을 켤지(CH-06)
    """

    turn_id: str
    mode: ExecutionMode
    input_message: Message
    state: ConversationState = field(default_factory=ConversationState)
    conversation_id: str | None = None
    reasoning: bool = False


@dataclass(frozen=True)
class TurnStarted:
    """턴을 시작했다는 사건."""

    turn_id: str


@dataclass(frozen=True)
class AnswerDelta:
    """한국어 점검을 마친 답의 조각. 문장 단위로 나옵니다."""

    text: str


@dataclass(frozen=True)
class ReasoningChunk:
    """추론 내용의 조각. 화면에는 접어서 보이고 음성으로는 읽지 않습니다."""

    text: str


@dataclass(frozen=True)
class AnswerRestarted:
    """지금까지 보낸 답을 버리고 처음부터 다시 답한다는 사건. 화면은 보이던 답을 지웁니다."""


@dataclass(frozen=True)
class ToolStarted:
    """도구 실행을 시작했다는 사건."""

    call: ToolCall


@dataclass(frozen=True)
class ToolFinished:
    """도구 실행이 끝났다는 사건."""

    call_id: str
    is_error: bool


@dataclass(frozen=True)
class TurnResult:
    """
    턴의 결과.

    @param outcome: 어떻게 끝났는지
    @param stop_reason: 한도나 오류로 멈췄으면 그 까닭
    @param answer: 마지막 답의 글
    @param new_messages: 대화 기록에 더할 메시지(이번 입력, 모델의 답, 도구 결과)
    @param trace: 실행 기록
    """

    turn_id: str
    outcome: TurnOutcome
    stop_reason: StopReason | None
    answer: str
    new_messages: tuple[Message, ...]
    trace: TurnTrace


@dataclass(frozen=True)
class TurnCompleted:
    """턴이 끝났다는 사건. 언제나 마지막 사건입니다."""

    result: TurnResult


TurnEvent = (
    TurnStarted
    | AnswerDelta
    | ReasoningChunk
    | AnswerRestarted
    | ToolStarted
    | ToolFinished
    | TurnCompleted
)


@dataclass
class _CallOutcome:
    """모델 호출 한 번(다시 생성 포함)의 결과를 담아 오는 그릇."""

    text: str = ""
    reasoning: str = ""
    tool_calls: tuple[ToolCall, ...] = ()
    usage: Usage | None = None
    format_error: bool = False
    over_time: bool = False
    # 출력 한도에 닿아 응답이 끊겼는지.
    truncated: bool = False
    # 끊긴 응답의 끝맺지 못한 마지막 문장. 이어 쓰게 하면 버리고, 그러지 못하면 그대로 내보냅니다.
    cut_tail: list[str] = field(default_factory=list)
    # 답 대신 글로 적어 낸 도구 호출의 도구 이름. 그 글은 내보내지 않습니다.
    written_calls: list[str] = field(default_factory=list)
    # 도구 없이 끝난 응답에서 일을 했다는 문장부터 잡아 둔 문장. 도구 실행 단계가 도구를 받으면 버리고,
    # 받지 않으면 그때 내보냅니다. 아직 `text`에 들지 않았습니다.
    held: list[str] = field(default_factory=list)

    @property
    def spoken(self) -> str:
        """이 응답이 한 말 전체(잡아 둔 문장까지)."""
        return self.text + "".join(self.held)


@dataclass
class _TurnState:
    """턴이 도는 동안 쌓이는 값."""

    turn_messages: list[Message] = field(default_factory=list)
    model_calls: list[ModelCallTrace] = field(default_factory=list)
    tool_calls: list[ToolCallTrace] = field(default_factory=list)
    context: AssembledContext | None = None
    last_request: ChatRequest | None = None
    language_retries: int = 0
    language_stripped: bool = False
    tool_steps: int = 0
    answer: str = ""
    finished: bool = False
    crashed: bool = False
    # 앞선 모델 호출이 내보낸 글이 있어, 다음에 내보낼 글 앞에 줄을 바꿔야 하는지.
    break_before_next: bool = False
    # 직전에 받은 도구 호출이 모두 이번 턴에 이미 성공한 호출의 되풀이여서 하나도 실행하지 않았는지.
    only_repeats: bool = False
    # 앞선 모델 호출들이 이번 턴에 내보낸 문장. 같은 말을 두 번 내보내지(읽지) 않는 데 씁니다.
    said: list[str] = field(default_factory=list)
    # 이번 턴에 쓴, 지금 화면이나 웹 페이지를 다루는 도구의 이름(browser_click 따위).
    page_tools: set[str] = field(default_factory=set)
    # 도구가 정해 준 답(멈춘 화면 조작). 있으면 모델을 다시 부르지 않고 이 글로 턴을 끝냅니다.
    final_answer: str | None = None
    # 바로 앞의 메시지가 출력 한도에서 끊긴 답이라, 다음 응답을 그 메시지에 이어 붙여야 하는지.
    joins_cut_answer: bool = False


def _engine_stop_reason(error: EngineError) -> StopReason:
    """엔진 오류를 멈춘 까닭으로 바꿉니다."""
    if isinstance(error, EngineUnavailableError):
        return StopReason.ENGINE_UNAVAILABLE
    if isinstance(error, EngineTimeoutError):
        return StopReason.ENGINE_TIMEOUT
    return StopReason.ENGINE_ERROR


def _is_passing_failure(error: EngineError) -> bool:
    """
    엔진 오류가 잠깐의 끊김이라 곧바로 다시 불러 볼 만한지 봅니다.

    접속하지 못했거나, 연결이 끊겼거나, 서버가 5xx를 답한 경우입니다. 제때 답하지 않은 경우는 이미
    오래 기다린 뒤라 다시 부르지 않고, 4xx는 요청이 틀린 것이라 다시 불러도 같습니다.

    @param error: 엔진 오류
    @returns: 다시 불러 볼 만하면 True
    """
    if isinstance(error, EngineUnavailableError):
        return True
    if isinstance(error, EngineResponseError):
        return error.status_code is None or error.status_code >= _SERVER_ERROR_STATUS
    return False


def _mentions_tool(text: str, name: str) -> bool:
    """글에 도구 이름이 낱말로 나오는지 봅니다. 다른 이름의 일부(`open_program_list`)는 셈하지 않습니다."""
    return re.search(rf"(?<![A-Za-z0-9_.-]){re.escape(name)}(?![A-Za-z0-9_-])", text) is not None


# 한 턴에서 모델을 여러 번 부를 때 앞 호출의 글과 다음 호출의 글 사이에 넣는 줄바꿈.
# 넣지 않으면 "확인하겠습니다.다시 확인하겠습니다."처럼 붙어 보입니다.
_CALL_BREAK = "\n\n"


def _answer_delta(state: _TurnState, text: str) -> AnswerDelta:
    """
    내보낼 답의 조각을 만듭니다. 앞선 모델 호출이 글을 내보냈으면 이 호출의 첫 조각 앞에서 줄을 바꿉니다.

    @param state: 턴의 상태
    @param text: 내보낼 글
    @returns: 답의 조각
    """
    if not state.break_before_next:
        return AnswerDelta(text)
    state.break_before_next = False
    return AnswerDelta(_CALL_BREAK + text.lstrip())


def _unused_tools(
    tools: Sequence[ToolDefinition], state: "_TurnState"
) -> tuple[ToolDefinition, ...]:
    """이번 턴에 아직 실행하지 않은 도구를 고릅니다."""
    used = {call.name for call in state.tool_calls}
    return tuple(tool for tool in tools if tool.name not in used)


def _named_in(tools: Sequence[ToolDefinition], texts: Sequence[str]) -> tuple[ToolDefinition, ...]:
    """글 가운데 어느 하나에라도 이름이 낱말로 나오는 도구를 고릅니다."""
    return tuple(tool for tool in tools if any(_mentions_tool(text, tool.name) for text in texts))


def _written_tool_call(sentence: str, tools: Sequence[ToolDefinition]) -> str | None:
    """
    문장이 도구 호출을 글로 적은 것('create_folder(path="C:\\\\a")')이면 그 도구 이름을 돌려줍니다.

    작은 모델은 도구를 부르는 대신 호출을 답에 글로 적곤 합니다. 문장 전체가 이 턴에 준 도구의
    호출 꼴일 때만 셉니다. "open_program을 불렀습니다"처럼 도구 이름이 들어간 말은 세지 않습니다.
    """
    match = _WRITTEN_CALL.fullmatch(sentence)
    if match is None:
        return None
    name = match.group(1)
    return name if any(tool.name == name for tool in tools) else None


# 도구의 인자를 글로 적은 줄("goal: 검색창에 스텔라장 노래를 입력한다", "**element**: 4").
_WRITTEN_ARGUMENT = re.compile(r"\s*[`*]*([A-Za-z_][A-Za-z0-9_]*)[`*]*\s*[:=]\s*\S.*", re.DOTALL)


def _written_argument(sentence: str, tools: Sequence[ToolDefinition]) -> bool:
    """
    문장이 도구의 인자를 글로 적은 줄인지 봅니다. 사용자에게 하는 말이 아니므로 내보내지 않습니다.

    작은 모델은 도구를 부르는 대신 "goal: …"처럼 인자를 답에 적고 멈추곤 합니다. 줄 첫머리의 이름이
    이 턴에 준 도구의 인자 이름일 때만 셉니다.
    """
    match = _WRITTEN_ARGUMENT.fullmatch(sentence)
    if match is None:
        return False
    key = match.group(1)
    for tool in tools:
        properties = tool.parameters.get("properties")
        if isinstance(properties, dict) and key in properties:
            return True
    return False


def _first_person(sentence: str) -> str:
    """
    문장 첫머리의 "프라이데이가/는/,"를 "제가/저는/(없음)"으로 바꿉니다. 문장 가운데의 이름은 두습니다.

    "결론적으로," "요약하면," 같은 말머리도 뗍니다. '결론을 먼저 적는다'는 답변 규칙을 작은 모델이 말머리로
    따라 적곤 하는데, 짧은 답 앞에 붙으면 어색합니다.
    """
    preface = _PREFACE.match(sentence)
    if preface is not None and sentence[preface.end() :].strip():
        sentence = preface.group(1) + sentence[preface.end() :]
    match = _OWN_NAME_SUBJECT.match(sentence)
    if match is None:
        return sentence
    particle = match.group(2) or match.group(3)
    return match.group(1) + _FIRST_PERSON[particle] + sentence[match.end() :]


def _turn_reasoning(state: "_TurnState") -> tuple[str, ...]:
    """이번 턴에 모델이 앞서 한 생각을 모읍니다."""
    return tuple(
        message.reasoning
        for message in state.turn_messages
        if message.role is Role.ASSISTANT and message.reasoning
    )


def _string_values(value: object) -> list[str]:
    """도구 인자에 든 글을 모두 꺼냅니다(목록과 사전 안까지)."""
    if isinstance(value, str):
        return [value]
    if isinstance(value, dict):
        return [text for item in value.values() for text in _string_values(item)]
    if isinstance(value, list | tuple):
        return [text for item in value for text in _string_values(item)]
    return []


# 영어로 답해도 되는 요청: 한글이 없거나, 영어·번역을 말함.
_ENGLISH_REQUEST = re.compile(r"영어|영문|번역|통역|english|translate", re.IGNORECASE)
_HANGUL = re.compile(r"[가-힣]")
_LATIN_WORD = re.compile(r"[A-Za-z]+(?:'[A-Za-z]+)?")
# 한글 없이 영어 낱말이 이만큼 넘고 영어 문장의 기능어도 여럿이면 생각이 새어 나온 것으로 봅니다.
# 프로그램 이름이나 제목("Microsoft Edge WebView2 Runtime")은 기능어가 드물어 걸리지 않습니다.
_STRAY_ENGLISH_WORDS = 8
_STRAY_FUNCTION_WORDS = 2
_FUNCTION_WORDS = frozenset(
    {"the", "is", "are", "was", "i", "to", "this", "that", "should", "need", "will", "it", "my"}
)


# 하네스가 사용자 메시지에 붙이는 블록의 꼬리표.
_BLOCK_OPEN = re.compile(r"<(?:" + "|".join(kind.value for kind in BlockKind) + r")>")
_BLOCK_CLOSE = re.compile(r"</(?:" + "|".join(kind.value for kind in BlockKind) + r")>")


# 블록을 베낀 것이 아니라 이름만 말한 꼴("`<situation>` 블록에 적힌"). 꼬리표의 꺾쇠만 떼고 글은 둡니다.
# 이것을 베낀 블록의 시작으로 읽으면 닫는 꼬리표가 오지 않아 그 뒤의 답이 모두 사라집니다.
_BLOCK_MENTION = re.compile(
    r"[`'\"]<(" + "|".join(kind.value for kind in BlockKind) + r")>[`'\"]"
    r"|<(" + "|".join(kind.value for kind in BlockKind) + r")>(?=[`'\"]|\s*블록)"
)


def _without_echoed_block(sentence: str, in_block: bool) -> tuple[str, bool]:
    """
    문장에서 하네스의 블록을 베껴 쓴 부분(여는 꼬리표부터 닫는 꼬리표까지)을 뺍니다.

    @param sentence: 답의 문장
    @param in_block: 앞 문장까지 블록 안이었는지
    @returns (남은 글, 이 문장 뒤에도 블록 안인지). 남은 글이 비면 문장을 통째로 뺍니다.
    """
    kept: list[str] = []
    rest = sentence
    if not in_block:
        rest = _BLOCK_MENTION.sub(lambda match: match.group(1) or match.group(2), rest)
    while rest:
        if in_block:
            closed = _BLOCK_CLOSE.search(rest)
            if closed is None:
                return "".join(kept), True
            rest = rest[closed.end() :]
            in_block = False
            continue
        opened = _BLOCK_OPEN.search(rest)
        if opened is None:
            kept.append(rest)
            break
        kept.append(rest[: opened.start()])
        rest = rest[opened.end() :]
        in_block = True
    return "".join(kept), in_block


def _english_welcome(request_text: str) -> bool:
    """사용자의 말로 보아 영어 문장이 답에 나와도 되는지 봅니다."""
    return _HANGUL.search(request_text) is None or _ENGLISH_REQUEST.search(request_text) is not None


def _stray_english(sentence: str) -> bool:
    """
    한글 없이 영어 낱말이 여럿 이어진 문장인지 봅니다.

    작은 모델은 도구 없이 답하게 하면 "*   The tool result indicated an error..."처럼 영어로 적은 생각을
    답으로 내보내곤 합니다. 코드 표시(`…`) 안의 낱말은 세지 않습니다.
    """
    if _HANGUL.search(sentence) is not None:
        return False
    plain = re.sub(r"`[^`]*`", " ", sentence)
    words = [word.lower() for word in _LATIN_WORD.findall(plain)]
    if len(words) < _STRAY_ENGLISH_WORDS:
        return False
    return sum(word in _FUNCTION_WORDS for word in words) >= _STRAY_FUNCTION_WORDS


def _show_executed_arguments(state: "_TurnState", call_id: str, arguments: dict[str, Any]) -> None:
    """
    이번 턴의 기록에서 이 호출의 인자를 실제로 실행한 인자로 바꿉니다.

    "한 줄 더 반가워라고 써줘"에 모델은 "반가워"를 적으라고 했지만 도구 쪽은 줄바꿈을 붙여 적었습니다. 기록이
    모델이 부른 대로 남아 있으면 모델은 결과("줄바꿈 1번")와 어긋난다고 보고 같은 호출을 되풀이합니다.
    """
    for index in range(len(state.turn_messages) - 1, -1, -1):
        message = state.turn_messages[index]
        if not any(call.id == call_id for call in message.tool_calls):
            continue
        calls = tuple(
            call.model_copy(update={"arguments": arguments}) if call.id == call_id else call
            for call in message.tool_calls
        )
        state.turn_messages[index] = message.model_copy(update={"tool_calls": calls})
        return


def _carriers(
    tools: Sequence[ToolDefinition], state: "_TurnState", texts: Sequence[str]
) -> tuple[ToolDefinition, ...]:
    """이번 턴에 사용자가 준 글(texts) 가운데 하나라도 인자로 받은 적이 있는 도구를 고릅니다."""
    given = [re.sub(r"\s+", "", text) for text in texts]
    names: set[str] = set()
    for message in state.turn_messages:
        for call in message.tool_calls:
            values = [re.sub(r"\s+", "", value) for value in _string_values(call.arguments)]
            if any(text in value for text in given for value in values):
                names.add(call.name)
    return tuple(tool for tool in tools if tool.name in names)


def _turn_backing(state: "_TurnState") -> list[str]:
    """이번 턴에 도구가 받은 인자 값과 돌려준 결과를 모읍니다. 답이 한 일의 근거입니다."""
    texts: list[str] = []
    for message in state.turn_messages:
        for call in message.tool_calls:
            texts.extend(_string_values(call.arguments))
        if message.role is Role.TOOL:
            texts.append(message.text)
    return texts


def _comparable(sentence: str) -> str:
    """문장을 견주려고 빈칸과 문장 부호를 뺍니다."""
    return re.sub(r"[\s.,!?~'\"“”‘’()]", "", sentence)


def _repeats_said(sentence: str, said: Sequence[str]) -> bool:
    """
    앞선 모델 호출이 이미 내보낸 문장과 거의 같은 문장인지 봅니다.

    작은 모델은 도구를 부르기 전에 "색을 기억했습니다"라고 말하고, 결과를 받은 뒤 같은 말을 또 하곤 합니다.
    음성으로는 같은 말을 두 번 듣게 되므로 뒤의 것을 내보내지 않습니다.
    """
    current = _comparable(sentence)
    if len(current) < _MIN_COMPARED_CHARACTERS:
        return False
    # "카카오톡을 실행하겠습니다" 뒤의 "카카오톡을 실행했습니다"는 글자는 거의 같아도 같은 말이 아닙니다.
    # 한 일을 알리는 말이라, 하겠다는 말과는 견주지 않습니다(버리면 "하겠습니다"만 남습니다).
    reports = reports_action(sentence)
    return any(
        difflib.SequenceMatcher(None, current, _comparable(earlier)).ratio() >= _SAME_SENTENCE_RATIO
        for earlier in said
        if not (reports and promises_action(earlier))
    )


def _joined_answer(cut: Message, rest: Message) -> Message:
    """
    출력 한도에서 끊긴 답과 그 뒤에 이어 쓴 응답을 assistant 메시지 하나로 합칩니다.

    화면에 이어 보낸 모양(응답 사이에 줄을 바꿈)과 같게 잇습니다.

    @param cut: 끊긴 데까지의 답
    @param rest: 이어 쓴 응답(도구 호출이 붙어 있을 수 있음)
    @returns: 합친 메시지
    """
    rest_text = rest.plain_text.lstrip()
    text = f"{cut.plain_text.rstrip()}{_CALL_BREAK}{rest_text}" if rest_text else cut.plain_text
    reasoning = "\n".join(part for part in (cut.reasoning, rest.reasoning) if part)
    # 토큰 수는 두 응답의 값을 모두 알 때만 더합니다. 모르면 조립기가 글로 어림합니다.
    token_count: int | None = None
    if cut.meta.token_count is not None and rest.meta.token_count is not None:
        token_count = cut.meta.token_count + rest.meta.token_count
    return assistant_message(
        text,
        tool_calls=rest.tool_calls,
        reasoning=reasoning or None,
        meta=rest.meta.model_copy(update={"token_count": token_count}),
    )


def _nudge_message(text: str) -> Message:
    """모델에 다시 하라고 알리는, 기록에 남기지 않는 알림 메시지를 만듭니다."""
    block = TextPart(text=text, block=BlockKind.EVENT)
    return user_message("", source=Source.SYSTEM_EVENT, blocks=(block,))


class TurnRunner:
    """
    턴 실행기. 자리 하나(엔진, 프로필, 실행 명세)에 묶여 있습니다.

    @param slot: 자리 이름
    @param engine: 추론 엔진
    @param spec: 자리별 실행 명세
    @param system_prompt: 지시문 조각을 이은 글
    @param assembler: 컨텍스트 조립기
    @param tools: 도구 제공자
    @param trace_sink: 실행 기록을 남기는 곳
    @param input_sink: 모델에 넣은 입력의 전문을 남기는 곳. 비우면 남기지 않습니다(TR-07).
    @param clock: 흐른 시간을 재는 시계(초)
    @param now: 지금 시각(UTC)을 주는 함수
    @param sleep: 정한 시간(초)만큼 기다리는 함수. 테스트에서 바꿔 끼웁니다.
    """

    def __init__(
        self,
        *,
        slot: str,
        engine: ChatEngine,
        spec: RunSpec,
        system_prompt: SystemPrompt,
        assembler: ContextAssembler,
        tools: ToolProvider,
        trace_sink: TraceSink,
        clock: Callable[[], float],
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
        input_sink: InputRecordSink | None = None,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        self._slot = slot
        self._sleep = sleep
        self._engine = engine
        self._spec = spec
        self._system_prompt = system_prompt
        self._assembler = assembler
        self._tools = tools
        self._trace_sink = trace_sink
        self._input_sink = input_sink
        self._clock = clock
        self._now = now

    def _generation(self) -> GenerationDefaults:
        """프로필의 생성 기본값에 실행 명세의 값을 덮어씁니다."""
        return self._engine.profile.generation.merged_with(self._spec.generation)

    def _allowed_scripts(self, request: TurnRequest) -> frozenset[Script]:
        """이번 말과 바로 앞의 사용자 말을 보고, 답에 허용할 다른 나라 글자를 정합니다."""
        previous = [
            message.plain_text for message in request.state.history if message.role is Role.USER
        ]
        texts = [*previous[-_LANGUAGE_CONTEXT_USER_TURNS:], request.input_message.plain_text]
        return allowed_scripts(texts)

    async def _tool_definitions(self, request: TurnRequest) -> Sequence[ToolDefinition]:
        """이 턴에 모델에 알려 줄 도구를 정합니다."""
        if self._spec.tools.bundle == "none" or not self._engine.profile.supports_tools:
            return ()
        return await self._tools.list_tools(request.mode, turn_id=request.turn_id)

    def _build_trace(
        self,
        request: TurnRequest,
        state: _TurnState,
        *,
        started_at: datetime,
        started_clock: float,
        outcome: TurnOutcome,
        stop_reason: StopReason | None,
    ) -> TurnTrace:
        """지금까지 쌓인 값으로 실행 기록을 만듭니다."""
        usage = state.context.usage if state.context is not None else None
        zone_tokens = (
            {
                "system": usage.system,
                "tools": usage.tools,
                "memory_summary": usage.memory_summary,
                "conversation_summary": usage.conversation_summary,
                "recent": usage.recent,
                "input": usage.input,
                "turn": usage.turn,
            }
            if usage is not None
            else {}
        )
        return TurnTrace(
            turn_id=request.turn_id,
            conversation_id=request.conversation_id,
            slot=self._slot,
            spec_label=self._spec.label,
            profile_id=self._engine.profile.id,
            prompt_pieces=self._system_prompt.pieces,
            mode=request.mode,
            started_at=started_at,
            duration_ms=int((self._clock() - started_clock) * _MILLISECONDS),
            model_calls=tuple(state.model_calls),
            tool_calls=tuple(state.tool_calls),
            zone_tokens=zone_tokens,
            dropped_messages=state.context.dropped_messages if state.context is not None else 0,
            language_retries=state.language_retries,
            language_stripped=state.language_stripped,
            tool_steps=state.tool_steps,
            outcome=outcome,
            stop_reason=stop_reason,
        )

    async def _record_input(self, request: TurnRequest, state: _TurnState) -> None:
        """마지막 모델 호출에 넣은 입력의 전문을 남깁니다. 모델을 한 번도 부르지 못했으면 남길 것이 없습니다."""
        last_request = state.last_request
        if self._input_sink is None or last_request is None:
            return
        record = TurnInputRecord(
            turn_id=request.turn_id,
            conversation_id=request.conversation_id,
            turn_index=request.input_message.meta.turn_index,
            messages=tuple(last_request.messages),
            tools=tuple(last_request.tools),
            generation=last_request.generation,
            reasoning=last_request.reasoning,
        )
        await self._input_sink.record(record)

    async def _call_model_retrying(
        self,
        request: TurnRequest,
        state: _TurnState,
        context: AssembledContext,
        allowed: frozenset[Script],
        tracker: LimitTracker,
        outcome: _CallOutcome,
        extra_messages: Sequence[Message],
    ) -> AsyncGenerator[TurnEvent]:
        """
        모델을 부르되, 추론 서버가 아무것도 주기 전에 잠깐 끊겼으면 조금 기다렸다 다시 부릅니다.

        이미 무엇이든 내보낸 뒤의 오류는 다시 부르지 않습니다(같은 말이 두 번 나가지 않게).
        다시 부른 횟수는 명세의 `limits.engine_retries`를 넘지 않고, 끊긴 호출은 실행 기록에 남깁니다.
        """
        retries_left = self._spec.limits.engine_retries
        while True:
            has_emitted = False
            call_started = self._clock()
            try:
                async for event in self._call_model(
                    request, state, context, allowed, tracker, outcome, extra_messages
                ):
                    has_emitted = True
                    yield event
                return
            except EngineError as error:
                can_retry = retries_left > 0 and not has_emitted and _is_passing_failure(error)
                if not can_retry or tracker.is_over_time():
                    raise
                retries_left -= 1
                state.model_calls.append(
                    ModelCallTrace(
                        index=len(state.model_calls),
                        total_ms=int((self._clock() - call_started) * _MILLISECONDS),
                        finish_reason=_FINISH_ENGINE_ERROR,
                        discarded=True,
                    )
                )
                # 끊긴 호출이 남긴 것을 비우고 다시 부릅니다.
                outcome.written_calls.clear()
                await self._sleep(_ENGINE_RETRY_SECONDS)

    async def _call_model(
        self,
        request: TurnRequest,
        state: _TurnState,
        context: AssembledContext,
        allowed: frozenset[Script],
        tracker: LimitTracker,
        outcome: _CallOutcome,
        extra_messages: Sequence[Message],
    ) -> AsyncGenerator[TurnEvent]:
        """
        모델을 한 번 부르고 답을 문장마다 점검해 내보냅니다.

        다른 나라 글자가 섞인 문장이 나오면 그 호출을 버리고 한 번 다시 생성합니다.
        다시 생성해도 섞이면 그 글자만 지우고 내보냅니다(CH-01).
        """
        max_retries = self._spec.limits.language_retries
        nudges: list[Message] = list(extra_messages)
        english_ok = _english_welcome(request.input_message.plain_text)
        keeps_markdown = _MARKDOWN_ASKED.search(request.input_message.plain_text) is not None
        tool_names = frozenset(tool.name for tool in context.tools)
        # 글로 시킨 요청에서는 도구를 부르기 전의 "열겠습니다"를 보이지 않습니다(음성은 먼저 대답합니다, R8).
        is_spoken = request.input_message.source is Source.VOICE
        hides_promise = request.input_message.source is Source.SCREEN and bool(context.tools)

        for attempt in range(max_retries + 1):
            is_last_attempt = attempt == max_retries
            splitter = SentenceSplitter()
            accumulator = ToolCallAccumulator()
            text_parts: list[str] = []
            reasoning_parts: list[str] = []
            usage: Usage | None = None
            finish_reason: str | None = None
            first_token_ms: int | None = None
            violated = False
            cut_tail: list[str] = []
            # 일을 했다는 문장과 그 뒤의 문장은 응답이 끝날 때까지 잡아 둡니다(도구를 부르면 버림).
            held: list[str] = []
            # 글로 시킨 요청의 "하겠습니다" 문장. 바로 도구를 부르면 버리고, 말이 이어지면 내보냅니다.
            promised: list[str] = []
            # 하네스의 블록을 베껴 쓰는 중인지.
            in_block = False
            call_started = self._clock()

            chat_request = ChatRequest(
                messages=(*context.messages, *nudges),
                tools=context.tools,
                generation=self._generation(),
                reasoning=request.reasoning,
            )
            state.last_request = chat_request

            async with aclosing(self._engine.stream_chat(chat_request)) as stream:
                async for event in stream:
                    if first_token_ms is None and not isinstance(event, Finished):
                        first_token_ms = int((self._clock() - call_started) * _MILLISECONDS)

                    # 문장이 완성될 때마다 점검해서 내보냅니다.
                    sentences: list[str] = []
                    if isinstance(event, TextDelta):
                        sentences = splitter.feed(event.text)
                    elif isinstance(event, ReasoningDelta):
                        reasoning_parts.append(event.text)
                        yield ReasoningChunk(event.text)
                    elif isinstance(event, ToolCallDelta):
                        accumulator.add(event)
                    else:
                        sentences = splitter.flush()
                        usage = event.usage
                        finish_reason = event.reason.value
                        # 출력 한도에서 끊겼으면 끝맺지 못한 마지막 문장은 바로 내보내지 않습니다.
                        # 이어 쓰게 할지는 루프가 정하고, 이어 쓰지 못할 때만 그대로 내보냅니다.
                        if event.reason is FinishReason.LENGTH:
                            cut_tail = sentences
                            sentences = []

                    # 띄어쓰기 없이 붙어 나온 문장("열겠습니다.열었습니다.")은 떼어서 하나씩 봅니다.
                    sentences = [piece for sentence in sentences for piece in unglued(sentence)]
                    for sentence in sentences:
                        # 특수 토큰이 글로 새어 나온 문장(여는 토큰 없이 쓴 도구 호출 따위)은 내보내지 않습니다.
                        # 한국어로 묻는 사용자에게 생각을 영어로 적은 문장이 답으로 새어 나온 것도 같습니다.
                        if not english_ok and _stray_english(sentence):
                            continue
                        if self._leaks_special_token(sentence):
                            continue
                        # 하네스가 붙인 블록(<situation> … </situation>)을 모델이 답에 베껴 쓰면, 여는
                        # 꼬리표부터 닫는 꼬리표까지의 문장을 내보내지 않습니다.
                        if in_block or _BLOCK_OPEN.search(sentence) is not None:
                            sentence, in_block = _without_echoed_block(sentence, in_block)
                            if not sentence.strip():
                                continue
                        # 도구 호출을 글로 적은 문장('create_folder(path="...")')은 사용자에게 보이거나
                        # 읽히면 안 됩니다. 내보내지 않고, 도구 실행 단계가 그 도구를 받도록 이름만 남깁니다.
                        written = _written_tool_call(sentence, context.tools)
                        if written is not None:
                            outcome.written_calls.append(written)
                            continue
                        # 인자를 글로 적은 줄("goal: …")도 사용자에게 하는 말이 아닙니다.
                        if _written_argument(sentence, context.tools):
                            continue
                        sentence = _first_person(sentence)
                        # 안쪽 사정인 도구의 영어 이름은 가리고, 대화 판이 그리지 않는 마크다운 기호는 지웁니다.
                        sentence = without_tool_names(sentence, tool_names)
                        if not keeps_markdown:
                            # 말로 한 요청의 답은 코드 블록과 표의 표시를 남깁니다. 읽지 않고 화면에서 보라고
                            # 알릴 내용을 음성 쪽이 그 표시로 가립니다(VR-05).
                            plain = without_markdown(sentence, keeps_blocks=is_spoken)
                            if not plain.strip():
                                continue
                            sentence = plain
                        # 답 끝에 버릇처럼 붙는 권유("더 자세한 내용이 필요하시면…")는 앞에 한 말이 있으면 뺍니다.
                        has_said = bool(text_parts or held or promised or state.said)
                        if has_said and is_closing_offer(sentence):
                            continue
                        # 앞선 호출이 이미 한 말은 다시 내보내지(읽지) 않습니다. 기록에는 그대로 남깁니다.
                        if _repeats_said(sentence, state.said):
                            text_parts.append(sentence)
                            continue
                        if hides_promise and not held and promises_action(sentence):
                            promised.append(sentence)
                            continue
                        # "메모장에 가나다를 작성했습니다"처럼 일을 했다는 문장은, 이 응답이나 뒤따르는 도구
                        # 실행 단계가 도구를 부르면 도구를 실행하기도 전에 한 말입니다. 그때까지 잡아 두고,
                        # 도구를 불렀으면 버립니다(기록에도 남기지 않아 다음 턴이 따라 하지 않게). 순서를 지키려고
                        # 그 뒤의 문장도 함께 잡아 둡니다. 도구 없이 끝나면 `_release_held`가 내보냅니다.
                        if (
                            held
                            or reports_action(sentence)
                            or self._guessing(state, context.tools, reasoning_parts, sentence)
                        ):
                            # 하겠다는 말 바로 뒤에 했다는 말이 오면("열겠습니다. 열었습니다.") 했다는 말만 남깁니다.
                            promised = []
                            held.append(sentence)
                            continue
                        # 말이 이어지면 잡아 둔 "하겠습니다"도 차례대로 함께 내보냅니다.
                        ready = [*promised, sentence]
                        promised = []
                        for piece in ready:
                            if is_clean(piece, allowed):
                                text_parts.append(piece)
                                yield _answer_delta(state, piece)
                                continue
                            if is_last_attempt:
                                cleaned = strip_foreign(piece, allowed)
                                state.language_stripped = True
                                text_parts.append(cleaned)
                                yield _answer_delta(state, cleaned)
                                continue
                            violated = True
                            break
                        if violated:
                            break

                    # 섞인 문장이 나왔으면 더 받지 않고 연결을 닫습니다.
                    if violated:
                        break

                    # 음성 대화의 전체 시간 제한: 받던 답은 여기까지로 하고 멈춥니다.
                    if tracker.is_over_time():
                        outcome.over_time = True
                        for sentence in [*held, *promised, *splitter.flush()]:
                            if self._leaks_special_token(sentence):
                                continue
                            cleaned = strip_foreign(sentence, allowed)
                            text_parts.append(cleaned)
                            yield _answer_delta(state, cleaned)
                        held = []
                        promised = []
                        break

            state.model_calls.append(
                ModelCallTrace(
                    index=len(state.model_calls),
                    prompt_tokens=usage.prompt_tokens if usage is not None else None,
                    completion_tokens=usage.completion_tokens if usage is not None else None,
                    cached_tokens=usage.cached_tokens if usage is not None else None,
                    first_token_ms=first_token_ms,
                    total_ms=int((self._clock() - call_started) * _MILLISECONDS),
                    finish_reason=finish_reason,
                    discarded=violated,
                )
            )

            # 버린 호출: 화면에 보이던 답을 지우게 하고, 다시 하라는 알림을 붙여 한 번 더 부릅니다.
            if violated:
                state.language_retries += 1
                if text_parts:
                    # 받는 쪽은 그때까지 받은 답을 모두 지우므로, 다시 받는 글 앞에서는 줄을 바꾸지 않습니다.
                    state.break_before_next = False
                    state.said.clear()
                    yield AnswerRestarted()
                nudges = [*extra_messages, _nudge_message(_LANGUAGE_NUDGE)]
                continue

            # 이 호출이 글을 내보냈으면, 다음 호출의 글은 줄을 바꿔 잇습니다.
            if text_parts:
                state.break_before_next = True
            state.said.extend(text_parts)
            outcome.text = "".join(text_parts)
            outcome.reasoning = "".join(reasoning_parts)
            outcome.usage = usage
            # 이 응답이 도구를 불렀으면 잡아 둔 문장은 실행 전에 한 말이라 버립니다.
            outcome.held = [] if accumulator.has_calls else [*held, *promised]
            if outcome.over_time:
                return
            outcome.truncated = finish_reason == FinishReason.LENGTH.value
            outcome.cut_tail = cut_tail
            try:
                outcome.tool_calls = accumulator.build()
            except ToolCallFormatError:
                outcome.format_error = True
            return

    async def _run_tools(
        self,
        request: TurnRequest,
        state: _TurnState,
        calls: Sequence[ToolCall],
        tracker: LimitTracker,
        stop: list[StopReason],
    ) -> AsyncGenerator[TurnEvent]:
        """
        모델이 요청한 도구를 순서대로 실행하고 결과를 이번 턴의 메시지에 더합니다.

        같은 도구를 같은 인자로 다시 부르면 앞선 호출이 실패했을 때만 실행합니다. 성공했던 호출은
        실행하지 않고 그렇다고 알립니다(메모장을 켜라는 말 한 번에 메모장이 여러 개 뜨지 않게).
        """
        turn_index = request.input_message.meta.turn_index
        typed_text = request.input_message.plain_text
        state.only_repeats = bool(calls)

        for position, listed in enumerate(calls):
            # 사용자가 적은 경로를 모델이 바꿔 썼으면(`\_`의 `\`가 빠짐) 적은 대로 되돌립니다.
            call = restore_typed_paths(listed, typed_text)

            # 같은 호출의 반복이 한도를 넘으면 실행하지 않고 멈춥니다.
            reason = tracker.before_tool_call(call)
            if reason is not None:
                stop.append(reason)
                return

            # 이미 성공한 호출은 실행하지 않고, 모델이 앞의 결과로 이어 가게 알립니다.
            if tracker.has_succeeded(call):
                state.turn_messages.append(
                    tool_message(
                        call.id,
                        _ALREADY_DONE,
                        meta=MessageMeta(created_at=self._now(), turn_index=turn_index),
                    )
                )
                continue

            state.only_repeats = False
            yield ToolStarted(call)
            started = self._clock()
            result = await self._tools.execute(call, turn_id=request.turn_id, mode=request.mode)
            state.tool_calls.append(
                ToolCallTrace(
                    name=call.name,
                    duration_ms=int((self._clock() - started) * _MILLISECONDS),
                    is_error=result.is_error,
                )
            )
            tracker.record_result(
                call, is_error=result.is_error, is_repeatable=result.is_repeatable
            )
            # 번호를 잘못 골라 실패한 누르기도, 다음 단계에서 같은 도구로 다시 해야 합니다.
            if result.operates_page:
                state.page_tools.add(call.name)
            if result.arguments is not None and result.arguments != call.arguments:
                _show_executed_arguments(state, call.id, result.arguments)
                # 기록에 보인 인자 그대로 다시 불러도 이미 한 일로 봅니다.
                tracker.record_result(
                    call.model_copy(update={"arguments": result.arguments}),
                    is_error=result.is_error,
                    is_repeatable=result.is_repeatable,
                )

            text = result.text
            if tracker.take_repeat_warning():
                text = f"{text}{_REPEAT_WARNING}"
            state.turn_messages.append(
                tool_message(
                    call.id,
                    text,
                    source=result.source,
                    trust=result.trust,
                    meta=MessageMeta(
                        created_at=self._now(), turn_index=turn_index, sensitive=result.sensitive
                    ),
                )
            )
            yield ToolFinished(call_id=call.id, is_error=result.is_error)

            # 허락하지 않은 동작이 거부돼 턴을 멈춰야 하면, 남은 도구와 모델 호출을 하지 않습니다.
            if result.ends_turn:
                stop.append(StopReason.TOOL_REFUSED)
                return

            # 도구가 답을 정해 주었으면(멈춘 화면 조작) 남은 도구는 실행하지 않습니다. 작은 모델은 멈춘 결과를
            # 받고도 일을 끝낸 듯 답을 지어냈습니다(계산기 조작이 멈췄는데 "12 더하기 34의 결과는 46입니다").
            if result.final_answer is not None:
                state.final_answer = result.final_answer
                for skipped in calls[position + 1 :]:
                    state.turn_messages.append(
                        tool_message(
                            skipped.id,
                            _SKIPPED_AFTER_ANSWER,
                            meta=MessageMeta(created_at=self._now(), turn_index=turn_index),
                        )
                    )
                return

    def _tool_step_available(self, tools: Sequence[ToolDefinition]) -> bool:
        """도구 실행 단계를 따로 부를 수 있는지 봅니다(명세가 켜 두었고 엔진이 도구 호출을 강제할 수 있음)."""
        return (
            bool(tools) and self._spec.tools.separate_step and self._engine.profile.can_require_tool
        )

    async def _step_after_repeat(
        self,
        request: TurnRequest,
        state: _TurnState,
        tools: Sequence[ToolDefinition],
        tracker: LimitTracker,
        stop: list[StopReason],
    ) -> AsyncGenerator[TurnEvent]:
        """
        이미 성공한 호출만 되풀이했을 때, 생각에서 쓰기로 한 다음 도구를 도구 실행 단계로 받아 실행합니다.

        작은 모델은 "메모장 켜서 하이라고 적어 줘"에서 생각으로는 `open_program` 다음에 `type_text`를 쓰기로
        해 놓고도 `open_program`만 거듭 부르다가, 적지 않은 글을 적었다고 답하곤 합니다. 되풀이를 알리는 것만으로는
        다음 단계로 넘어가지 못하므로, 이번 턴의 생각에 이름이 나온 아직 쓰지 않은 도구와 '할 일 없음'만 주고
        하나를 고르게 합니다. 생각에 그런 도구가 없으면 되풀이 알림만 두고 모델이 답하게 합니다.
        """
        if not self._tool_step_available(tools):
            return
        candidates = _named_in(_unused_tools(tools, state), _turn_reasoning(state))
        if not candidates or tracker.before_model_call() is not None:
            return

        context = self._assembler.assemble(
            request.state,
            request.input_message,
            tools=tools,
            turn_messages=state.turn_messages,
        )
        state.context = context
        calls = await self._tool_step(request, state, context, candidates)
        if not calls:
            return
        state.turn_messages.append(
            assistant_message(
                "",
                tool_calls=calls,
                meta=MessageMeta(
                    created_at=self._now(), turn_index=request.input_message.meta.turn_index
                ),
            )
        )
        async for event in self._run_tools(request, state, calls, tracker, stop):
            yield event

    def _guessing(
        self,
        state: _TurnState,
        tools: Sequence[ToolDefinition],
        reasoning_parts: Sequence[str],
        sentence: str,
    ) -> bool:
        """
        도구를 하나도 실행하기 전에, 도구를 쓸 생각을 하면서 내놓은 사실 문장인지 봅니다.

        "지금 화면 밝기가 몇이야?"에 get_system_settings를 쓰려고 생각하면서 "밝기는 50입니다"라고 먼저
        답하는 일이 있습니다. 도구의 결과를 보기 전에 한 말이라 짐작입니다. 일을 했다는 문장처럼 잡아 두고,
        도구 실행 단계가 도구를 받으면 버립니다. "확인하겠습니다" 같은 약속은 잡지 않습니다.
        """
        if state.tool_calls or not tools or promises_action(sentence):
            return False
        return bool(_named_in(tools, ("".join(reasoning_parts),)))

    def _said_nothing(
        self, state: _TurnState, outcome: _CallOutcome, stop: Sequence[StopReason]
    ) -> bool:
        """
        이번 턴이 한 말도, 쓴 도구도 없이 끝나려는지 봅니다. 멈춘 까닭이 있으면(한도, 시간) 셈하지 않습니다.

        @returns: 사용자에게 보일 답이 하나도 없으면 True
        """
        if stop or outcome.tool_calls or outcome.over_time:
            return False
        if state.said or outcome.text.strip():
            return False
        return not any(message.role is Role.TOOL for message in state.turn_messages)

    async def _release_held(
        self, state: _TurnState, outcome: _CallOutcome, allowed: frozenset[Script]
    ) -> AsyncGenerator[TurnEvent]:
        """
        도구 없이 끝난 응답에서 잡아 두었던 문장을 차례대로 내보내고 답에 더합니다.

        다시 생성할 때가 지났으므로 다른 나라 글자가 섞였으면 그 글자만 지웁니다.
        """
        if not outcome.held:
            return
        # 같은 응답의 앞 문장에 이어지므로 줄을 바꾸지 않습니다.
        if outcome.text:
            state.break_before_next = False
        for sentence in outcome.held:
            cleaned = sentence
            if not is_clean(sentence, allowed):
                cleaned = strip_foreign(sentence, allowed)
                state.language_stripped = True
            outcome.text += cleaned
            state.said.append(cleaned)
            yield _answer_delta(state, cleaned)
        outcome.held = []
        state.break_before_next = True

    async def _release_cut_tail(
        self, state: _TurnState, outcome: _CallOutcome, allowed: frozenset[Script]
    ) -> AsyncGenerator[TurnEvent]:
        """
        출력 한도에서 끊긴 응답을 이어 쓰지 못할 때, 끝맺지 못한 마지막 문장을 내보내고 답에 더합니다.

        다시 생성할 때가 지났으므로 다른 나라 글자가 섞였으면 그 글자만 지웁니다.
        """
        # 같은 응답의 앞 문장에 이어지므로 줄을 바꾸지 않습니다.
        if outcome.text:
            state.break_before_next = False
        for sentence in outcome.cut_tail:
            if self._leaks_special_token(sentence):
                continue
            cleaned = sentence
            if not is_clean(sentence, allowed):
                cleaned = strip_foreign(sentence, allowed)
                state.language_stripped = True
            outcome.text += cleaned
            state.said.append(cleaned)
            yield _answer_delta(state, cleaned)
        outcome.cut_tail = []
        if outcome.text:
            state.break_before_next = True

    def _answer_from_tool(self, state: _TurnState, turn_index: int | None) -> AnswerDelta | None:
        """
        도구가 정해 준 답이 있으면 이번 턴의 답으로 기록하고, 내보낼 조각을 만듭니다.

        모델이 지은 글이 아니므로 한국어 점검이나 되풀이 점검을 거치지 않습니다.

        @returns: 내보낼 답의 조각. 도구가 답을 정해 주지 않았으면 None
        """
        answer = state.final_answer
        if answer is None:
            return None
        state.turn_messages.append(
            assistant_message(
                answer, meta=MessageMeta(created_at=self._now(), turn_index=turn_index)
            )
        )
        state.answer = answer
        state.said.append(answer)
        return _answer_delta(state, answer)

    def _leaks_special_token(self, sentence: str) -> bool:
        """답의 문장에 모델의 특수 토큰이 글로 들어 있는지 봅니다. 사용자에게 보이거나 읽히면 안 되는 글입니다."""
        return any(special in sentence for special in self._engine.profile.neutralize)

    def _tool_step_candidates(
        self,
        tools: Sequence[ToolDefinition],
        state: _TurnState,
        outcome: _CallOutcome,
        request_text: str,
    ) -> tuple[ToolDefinition, ...]:
        """
        말로만 답한 뒤 도구 실행 단계를 따로 부를지 정하고, 그 단계에 줄 도구를 고릅니다.

        작은 모델은 생각에서는 도구를 쓰기로 해 놓고, 생각이 끝난 뒤 첫머리에 글을 쓰기 시작하면
        "메모장을 열겠습니다"처럼 말만 하고 턴을 끝내곤 합니다. 그 답은 그대로 두고 도구만 따로 받습니다.
        생각에 이름이 나온 도구를 줍니다. 생각이 없으면, 답이 일을 했다(하겠다)고 말할 때 쓰지 않은
        도구를 모두 줍니다.
        이번 턴에 이미 쓴 도구는 주지 않습니다. 그 결과를 전하는 말에서 같은 일을 두 번 하지 않게 하면서도,
        "찾아본 뒤 실행하기"처럼 다음 단계를 말로만 하고 멈춘 경우에는 남은 도구를 받아 이어 갑니다.
        쓰지 않은 도구를 하나씩 쓰거나 '할 일 없음'에서 끝나므로, 단계가 끝없이 되풀이되지 않습니다.

        @returns 도구 실행 단계에 줄 도구. 부르지 않으면 빈 튜플
        """
        if not self._tool_step_available(tools):
            return ()
        if outcome.tool_calls or outcome.over_time:
            return ()
        unused = _unused_tools(tools, state)
        # 답에 글로 적어 낸 도구 호출도 그 도구를 쓰려던 것으로 봅니다.
        named = _named_in(unused, (outcome.reasoning, *outcome.written_calls))
        # 도구를 이미 쓴 턴은 여러 단계의 일입니다. 다음 단계를 하겠다고 말했거나("실행하겠습니다"),
        # 말 없이 생각만 하고 멈췄을 때만 이어 갑니다. "바꿨습니다"처럼 끝난 일을 알리는 답 뒤에는 주지
        # 않습니다: 그때의 생각은 "앞서 create_schedule로 만들었고 이제 update_schedule로 바꿨다"처럼
        # 한 일과 대안을 되짚으며 도구 이름을 늘어놓으므로, 다 한 일 위에 시키지 않은 일(알림을 하나 더
        # 만들기, 파일 만들기)을 더 하게 됩니다.
        if state.tool_calls:
            # "메모장, 계산기, 그림판 순서대로 켜줘"에 메모장만 열고 "계산기를 실행했습니다. 이제 그림판을
            # 실행하겠습니다"라고 하면, 늘어놓은 대상 가운데 남은 것은 앞 대상을 다룬 도구(open_program)의
            # 일입니다. 이미 쓴 도구라도 다시 줍니다(같은 인자의 되풀이는 한도가 막습니다).
            # 다만 웹 페이지나 화면을 다루는 도구는 같은 도구로 다음 단계를 이어 갑니다. "유튜브에서 스텔라장
            # 노래 틀어줘"에 검색까지 하고 "재생하겠습니다"라며 멈췄으면, 결과를 누르는 일은 검색 칸을 누른
            # 그 도구(browser_click)의 일입니다.
            used = tuple(tool for tool in tools if tool not in unused)
            page_named = tuple(
                tool
                for tool in _named_in(used, (outcome.reasoning,))
                if tool.name in state.page_tools
            )
            pending = unbacked_items(request_text, outcome.spoken, _turn_backing(state))
            carriers = _carriers(tools, state, listed_items(request_text)) if pending else ()
            if promises_action(outcome.spoken):
                if named:
                    return named
                if carriers:
                    return carriers
                # "기억하겠습니다"처럼 약속하는 말이라도, 생각이 이미 실행한 도구만 가리키면 한 일을 두고
                # 하는 말입니다. 남은 도구를 모두 주면 시키지 않은 일(클립보드에 넣기, 절차 저장)을 하게 됩니다.
                if _named_in(used, (outcome.reasoning,)):
                    return page_named
                return unused
            if not outcome.spoken.strip():
                return (*named, *page_named)
            if claims_action(outcome.spoken) and carriers:
                return carriers
            # 다만 "가나다라고 입력했습니다"처럼, 사용자가 적으라고 준 글을 다뤘다고 하는데 이번 턴의 어느
            # 도구도 그 글을 받거나 돌려주지 않았으면 말로만 한 것입니다. 사용자가 준 다른 글을 이미 받은 도구가
            # 있으면("오늘 할 일"을 적은 type_text) 남은 글("우유 사기")도 그 도구의 일이라 그 도구를 다시 줍니다.
            # 없으면 앞선 생각에서 쓰기로 한 도구를 줍니다.
            if claims_action(outcome.spoken) and unbacked_texts(
                request_text, outcome.spoken, _turn_backing(state)
            ):
                carriers = _carriers(tools, state, requested_texts(request_text))
                return carriers or _named_in(unused, _turn_reasoning(state))
            return ()
        if named:
            return named
        # 생각이 있는 첫 단계에서는 주지 않습니다: "오늘은 여기까지 하겠습니다" 같은 인사말에 도구를
        # 모두 주면 아무 도구나 고르는 일이 생깁니다. 생각이 없으면 한 일과 할 일을 모두 셉니다.
        if not outcome.reasoning and claims_action(outcome.spoken):
            return unused
        return ()

    async def _tool_step(
        self,
        request: TurnRequest,
        state: _TurnState,
        context: AssembledContext,
        candidates: Sequence[ToolDefinition],
    ) -> tuple[ToolCall, ...]:
        """
        답과 따로 도구 실행 단계를 부릅니다. 엔진이 출력을 도구 호출로 묶으므로 글은 나오지 않습니다.

        같은 입력에 고른 도구와 '할 일 없음'만 주고 하나를 고르게 합니다. '할 일 없음'을 골랐거나,
        형식이 틀렸거나, 엔진이 답하지 않으면 실행할 것이 없는 것으로 보고 이미 낸 답을 그대로 둡니다.

        @returns 실행할 도구 호출. 없으면 빈 튜플
        """
        chat_request = ChatRequest(
            messages=context.messages,
            tools=(*candidates, NO_ACTION_TOOL),
            generation=self._generation(),
            reasoning=request.reasoning,
            require_tool=True,
        )
        accumulator = ToolCallAccumulator()
        usage: Usage | None = None
        finish_reason: str | None = None
        first_token_ms: int | None = None
        started = self._clock()
        state.tool_steps += 1
        try:
            async with aclosing(self._engine.stream_chat(chat_request)) as stream:
                async for event in stream:
                    if first_token_ms is None and not isinstance(event, Finished):
                        first_token_ms = int((self._clock() - started) * _MILLISECONDS)
                    if isinstance(event, ToolCallDelta):
                        accumulator.add(event)
                    elif isinstance(event, Finished):
                        usage = event.usage
                        finish_reason = event.reason.value
        except EngineError:
            # 답은 이미 나갔으므로 턴을 실패로 돌리지 않습니다. 실행 기록에는 끝난 까닭 없이 남습니다.
            return ()
        finally:
            state.model_calls.append(
                ModelCallTrace(
                    index=len(state.model_calls),
                    prompt_tokens=usage.prompt_tokens if usage is not None else None,
                    completion_tokens=usage.completion_tokens if usage is not None else None,
                    cached_tokens=usage.cached_tokens if usage is not None else None,
                    first_token_ms=first_token_ms,
                    total_ms=int((self._clock() - started) * _MILLISECONDS),
                    finish_reason=finish_reason,
                    tool_step=True,
                )
            )

        try:
            calls = accumulator.build()
        except ToolCallFormatError:
            return ()
        offered = {tool.name for tool in candidates}
        return tuple(call for call in calls if call.name in offered)

    async def _loop(
        self,
        request: TurnRequest,
        state: _TurnState,
        tracker: LimitTracker,
        stop: list[StopReason],
    ) -> AsyncGenerator[TurnEvent]:
        """모델 호출과 도구 실행을 답이 나올 때까지 되풀이합니다."""
        tools = await self._tool_definitions(request)
        allowed = self._allowed_scripts(request)
        turn_index = request.input_message.meta.turn_index
        extra_messages: list[Message] = []
        # 켜지면 도구를 주지 않고 답만 받습니다(할 일이 끝났는데 성공한 호출만 되풀이할 때).
        answer_only = False

        while True:
            # 한도 확인: 모델 호출 수와 전체 시간.
            reason = tracker.before_model_call()
            if reason is not None:
                stop.append(reason)
                return

            offered = () if answer_only else tools
            context = self._assembler.assemble(
                request.state,
                request.input_message,
                tools=offered,
                turn_messages=state.turn_messages,
            )
            state.context = context

            outcome = _CallOutcome()
            async for event in self._call_model_retrying(
                request, state, context, allowed, tracker, outcome, extra_messages
            ):
                yield event
            extra_messages = []

            # 도구 호출의 형식 오류: 한 번은 다시 하라고 알리고, 또 틀리면 멈춥니다.
            if outcome.format_error:
                if not tracker.allow_format_retry():
                    stop.append(StopReason.TOOL_FORMAT)
                    return
                # 길이 한도에서 끊겨 인자를 읽지 못한 호출은 형식을 다시 적으라고 해도 또 끊깁니다.
                nudge = _CUT_CALL_NUDGE if outcome.truncated else _FORMAT_NUDGE
                extra_messages = [_nudge_message(nudge)]
                continue

            # 말로만 답했는데 도구를 쓰려 했으면: 답은 그대로 두고 도구 실행 단계를 따로 불러,
            # 받은 도구 호출을 그 답에 잇습니다. 한도에 닿았으면 부르지 않고 답만 남깁니다.
            candidates = self._tool_step_candidates(
                offered, state, outcome, request.input_message.plain_text
            )
            if candidates and tracker.before_model_call() is None:
                outcome.tool_calls = await self._tool_step(request, state, context, candidates)
            # 도구를 주지 않았는데 글로 도구 호출을 만들어 냈으면 실행하지 않습니다. 답할 말도 없이
            # 호출만 냈으면 같은 호출을 되풀이하는 것이므로, 빈 답으로 끝났다고 하지 않고 한도로 멈춥니다.
            if answer_only and outcome.tool_calls:
                outcome.tool_calls = ()
                if not outcome.spoken.strip():
                    stop.append(StopReason.REPEATED_TOOL_CALL)

            # 잡아 둔 "했습니다" 문장: 도구를 받았으면 실행 전에 한 말이라 버리고, 아니면 이제 내보냅니다.
            if outcome.tool_calls:
                outcome.held = []
            async for event in self._release_held(state, outcome, allowed):
                yield event

            # 출력 한도에서 끊긴 답: 도구 없이 끊겼고 한도가 남았으면 이어 쓰게 합니다. 그러지 못하면
            # 끝맺지 못한 마지막 문장까지 내보내고 여기까지를 답으로 합니다.
            continues = (
                outcome.truncated
                and not outcome.tool_calls
                and not outcome.over_time
                and not answer_only
                and tracker.allow_length_continuation()
            )
            if outcome.cut_tail and not continues:
                async for event in self._release_cut_tail(state, outcome, allowed):
                    yield event

            completion_tokens = outcome.usage.completion_tokens if outcome.usage else None
            message = assistant_message(
                outcome.text,
                tool_calls=outcome.tool_calls,
                reasoning=outcome.reasoning or None,
                meta=MessageMeta(
                    created_at=self._now(),
                    turn_index=turn_index,
                    token_count=completion_tokens,
                ),
            )
            # 끊긴 답에 이어 쓴 응답은 앞의 메시지와 하나로 합쳐, 답 하나로 기록합니다.
            if state.joins_cut_answer:
                message = _joined_answer(state.turn_messages.pop(), message)
                state.joins_cut_answer = False
            state.answer = message.plain_text

            if continues:
                # 끊긴 데까지를 모델이 다시 읽도록 턴에 넣어 두고(글이 없으면 넣지 않음), 이어 쓰라고 알립니다.
                has_text = bool(message.plain_text.strip())
                if has_text:
                    state.turn_messages.append(message)
                    state.joins_cut_answer = True
                nudge = _CUT_ANSWER_NUDGE if has_text else _CUT_THINKING_NUDGE
                extra_messages = [_nudge_message(nudge)]
                continue
            # 이번 턴에 한 말도 쓴 도구도 없이 끝났으면, 답이 없는 채로 두지 않고 정해 둔 말로 답합니다.
            if self._said_nothing(state, outcome, stop):
                message = message.model_copy(update={"parts": (TextPart(text=_NOTHING_SAID),)})
                state.answer = _NOTHING_SAID
                state.said.append(_NOTHING_SAID)
                yield _answer_delta(state, _NOTHING_SAID)
            state.turn_messages.append(message)

            if outcome.over_time:
                stop.append(StopReason.TIME_LIMIT)
                return
            if not outcome.tool_calls:
                return

            async for event in self._run_tools(request, state, outcome.tool_calls, tracker, stop):
                yield event
            if stop:
                return

            # 도구가 정해 준 답이 있으면 모델을 다시 부르지 않고 그 답으로 턴을 끝냅니다.
            tool_answer = self._answer_from_tool(state, turn_index)
            if tool_answer is not None:
                yield tool_answer
                return

            # 이미 성공한 호출만 되풀이했으면, 생각에서 쓰기로 한 다음 도구로 넘어가게 합니다.
            if state.only_repeats:
                async for event in self._step_after_repeat(request, state, tools, tracker, stop):
                    yield event
                if stop:
                    return
                tool_answer = self._answer_from_tool(state, turn_index)
                if tool_answer is not None:
                    yield tool_answer
                    return
                # 생각에서 쓰기로 한 다음 도구도 없으면 할 일은 끝났습니다. 같은 호출을 한도까지 되풀이하다
                # "하겠습니다"만 남기고 멈추지 않게, 도구 없이 한 일을 답하게 합니다. 따로 알림을 붙이지
                # 않습니다: 되풀이한 호출의 결과(_ALREADY_DONE)가 이미 한 일만 답하라고 알리고, 사용자 자리의
                # 알림을 더 붙이면 작은 모델은 그 알림에 "알겠습니다"라고 대꾸합니다.
                if state.only_repeats:
                    answer_only = True

    async def run(self, request: TurnRequest) -> AsyncGenerator[TurnEvent]:
        """
        턴 하나를 돌리고 사건을 차례로 내줍니다. 마지막 사건은 `TurnCompleted`입니다.

        @param request: 턴 요청
        """
        started_at = self._now()
        started_clock = self._clock()
        state = _TurnState()
        tracker = LimitTracker(
            mode_limits=limits_for(request.mode, self._spec.limits),
            limits=self._spec.limits,
            clock=self._clock,
        )
        stop: list[StopReason] = []
        outcome = TurnOutcome.COMPLETED

        try:
            yield TurnStarted(request.turn_id)
            try:
                async for event in self._loop(request, state, tracker, stop):
                    yield event
            except ContextOverflowError:
                stop.append(StopReason.CONTEXT_OVERFLOW)
                outcome = TurnOutcome.FAILED
            except EngineError as error:
                stop.append(_engine_stop_reason(error))
                outcome = TurnOutcome.FAILED
            except Exception:
                # 예상하지 못한 오류: 실패로 기록하고 부르는 쪽에 그대로 올립니다.
                state.crashed = True
                raise

            # 한도로 멈춘 경우와 오류로 멈춘 경우를 가릅니다.
            if stop and outcome is TurnOutcome.COMPLETED:
                outcome = TurnOutcome.LIMIT_REACHED
            stop_reason = stop[0] if stop else None

            trace = self._build_trace(
                request,
                state,
                started_at=started_at,
                started_clock=started_clock,
                outcome=outcome,
                stop_reason=stop_reason,
            )
            await self._trace_sink.record(trace)
            await self._record_input(request, state)
            state.finished = True

            yield TurnCompleted(
                TurnResult(
                    turn_id=request.turn_id,
                    outcome=outcome,
                    stop_reason=stop_reason,
                    answer=state.answer,
                    new_messages=(request.input_message, *state.turn_messages),
                    trace=trace,
                )
            )
        finally:
            # 끝까지 가지 못한 경우: 받는 쪽이 그만뒀으면 취소로, 오류가 났으면 실패로 기록을 남깁니다.
            if not state.finished:
                unfinished = TurnOutcome.FAILED if state.crashed else TurnOutcome.CANCELLED
                trace = self._build_trace(
                    request,
                    state,
                    started_at=started_at,
                    started_clock=started_clock,
                    outcome=unfinished,
                    stop_reason=None,
                )
                await asyncio.shield(self._trace_sink.record(trace))
