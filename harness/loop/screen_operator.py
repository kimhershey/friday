"""
@file screen_operator.py
@description 실행 루프(HRN-LOOP-02) — 화면 조작 모드의 한 걸음입니다. 화면 그림과 요소 목록을 보이고 다음 동작 하나를 받습니다(PC-06).
@module harness.loop.screen_operator

대화와 따로 도는 호출입니다. 지난 대화는 넣지 않고, 목표와 지금 화면, 최근에 한 동작만 보냅니다.
도구는 화면 동작만 줍니다. 동작을 실제로 수행하는 일과 되풀이는 부르는 쪽(백엔드)이 합니다.
"""

from collections.abc import Mapping, Sequence
from contextlib import aclosing
from dataclasses import dataclass
from enum import StrEnum
from typing import Any

from harness.engines.ports import (
    ChatEngine,
    ChatRequest,
    Finished,
    TextDelta,
    ToolCallDelta,
    ToolDefinition,
)
from harness.engines.profile import GenerationDefaults
from harness.messages import ImagePart, system_message, user_message
from harness.parsing.output_parser import ToolCallAccumulator, ToolCallFormatError

# 같은 화면에서 같은 동작을 고르게 낮은 온도로 답하게 합니다.
_CONTROL_TEMPERATURE = 0.1
# 모델이 도구를 부르지 않았거나 인자가 틀렸을 때 다시 물어보는 횟수.
_FORMAT_RETRIES = 1
SCROLL_AMOUNT_MAX = 10
# 같은 자리를 한 번에 연달아 누를 수 있는 최대 횟수("1을 스무 번 눌러 줘").
CLICK_TIMES_MAX = 30
_KEY_SEPARATOR = "+"

_GOAL_LINE = "[목표] {goal}"
_WINDOW_LINE = "[찍은 창] {window}"
_SIZE_LINE = "[그림 크기] 가로 {width}, 세로 {height}"
_ELEMENTS_HEADING = "[화면 요소]"
_NO_ELEMENTS = "(읽은 요소가 없습니다. 그림을 보고 자리로 가리켜야 합니다)"
_ELEMENT_LINE = '{number}. {kind} "{name}"'
_ELEMENT_DISABLED = " (쓸 수 없음)"
_ELEMENTS_CUT = "(요소가 더 있지만 여기까지만 적었습니다)"
_PAST_HEADING = "[지금까지 한 동작]"
_NO_PAST = "(아직 없습니다)"
_PAST_LINE = "{order}) {action} → {result}"
_PAST_SKIPPED = "(앞의 {count}개는 줄였습니다)"
_STEPS_LEFT_LINE = "[남은 동작 수] {count}"
_NO_STEPS_LEFT_LINE = "[남은 동작 수] 0 — 더 동작할 수 없습니다. 그림에서 목표를 이뤘는지 확인해 done이나 fail만 부릅니다."
_RETRY_NOTICE = "[알림] 앞의 답은 쓸 수 없었습니다({reason}). 도구를 정확히 하나만 불러 주세요."

_NO_CALL = "도구를 부르지 않았습니다"
# 도구를 부르지 않은 답의 모양(글의 길이와 끝난 까닭). 화면의 내용은 넣지 않습니다.
_NO_CALL_SHAPE = "글 {length}자, 끝남 {finish}"
_MANY_CALLS = "도구를 한 번에 여러 개 불렀습니다"
_UNKNOWN_ACTION = "없는 도구입니다: {name}"
_NO_TARGET = "누를 요소의 번호(element)나 자리(x, y)가 있어야 합니다"
_BAD_NUMBER = "{field}의 값이 수가 아닙니다"
_NO_KEYS = "누를 키(keys)가 있어야 합니다"
_NO_TEXT = "적을 글(text)이 있어야 합니다"
_BAD_DIRECTION = "굴릴 방향(direction)은 up이나 down이어야 합니다"


class StepKind(StrEnum):
    """화면 조작의 한 걸음으로 고를 수 있는 동작."""

    CLICK = "click"
    DOUBLE_CLICK = "double_click"
    RIGHT_CLICK = "right_click"
    HOVER = "hover"
    SCROLL = "scroll"
    PRESS_KEYS = "press_keys"
    TYPE_TEXT = "type_text"
    WAIT = "wait"
    DONE = "done"
    FAIL = "fail"


_POINTING_KINDS = frozenset(
    {StepKind.CLICK, StepKind.DOUBLE_CLICK, StepKind.RIGHT_CLICK, StepKind.HOVER}
)

_TARGET_PROPERTIES: dict[str, Any] = {
    "element": {"type": "integer", "description": "[화면 요소]의 번호"},
    "x": {"type": "integer", "description": "목록에 없을 때만: 그림 위의 가로 자리(화소)"},
    "y": {"type": "integer", "description": "목록에 없을 때만: 그림 위의 세로 자리(화소)"},
}


def _tool(name: StepKind, description: str, properties: dict[str, Any]) -> ToolDefinition:
    parameters = {"type": "object", "properties": properties, "additionalProperties": False}
    return ToolDefinition(name=name.value, description=description, parameters=parameters)


# 화면 조작 모드에서 모델에 주는 도구. 순서를 바꾸지 않습니다(앞부분 재사용).
SCREEN_ACTION_TOOLS: tuple[ToolDefinition, ...] = (
    _tool(
        StepKind.CLICK,
        "요소나 자리를 마우스 왼쪽 버튼으로 누릅니다. 같은 것을 여러 번 눌러야 하면 times에 횟수를 넣어 "
        "한 번에 누릅니다.",
        {
            **_TARGET_PROPERTIES,
            "times": {
                "type": "integer",
                "minimum": 1,
                "maximum": CLICK_TIMES_MAX,
                "description": "연달아 누를 횟수. 비우면 1",
            },
        },
    ),
    _tool(StepKind.DOUBLE_CLICK, "요소나 자리를 두 번 눌러 엽니다.", _TARGET_PROPERTIES),
    _tool(
        StepKind.RIGHT_CLICK,
        "요소나 자리를 오른쪽 버튼으로 눌러 메뉴를 엽니다.",
        _TARGET_PROPERTIES,
    ),
    _tool(StepKind.HOVER, "누르지 않고 마우스만 올려 둡니다.", _TARGET_PROPERTIES),
    _tool(
        StepKind.SCROLL,
        "화면을 위나 아래로 굴립니다. 요소나 자리를 주지 않으면 창의 가운데에서 굴립니다.",
        {
            **_TARGET_PROPERTIES,
            "direction": {"type": "string", "enum": ["up", "down"]},
            "amount": {
                "type": "integer",
                "minimum": 1,
                "maximum": SCROLL_AMOUNT_MAX,
                "description": "굴릴 칸 수. 비우면 3",
            },
        },
    ),
    _tool(
        StepKind.PRESS_KEYS,
        "키 하나나 함께 누르는 키 묶음을 누릅니다.",
        {
            "keys": {
                "type": "string",
                "description": "예: enter, tab, escape, ctrl+s, alt+f4, ctrl+shift+n",
            }
        },
    ),
    _tool(
        StepKind.TYPE_TEXT,
        "지금 커서가 있는 칸에 글을 적습니다. Enter는 누르지 않습니다.",
        {"text": {"type": "string", "description": "적을 글"}},
    ),
    _tool(StepKind.WAIT, "화면이 바뀌기를 잠깐 기다린 뒤 다시 봅니다.", {}),
    _tool(
        StepKind.DONE,
        "목표를 이뤘을 때 부릅니다.",
        {"summary": {"type": "string", "description": "그림에서 확인한 결과"}},
    ),
    _tool(
        StepKind.FAIL,
        "목표를 이룰 수 없을 때 부릅니다.",
        {"reason": {"type": "string", "description": "할 수 없는 까닭"}},
    ),
)

_DEFAULT_SCROLL_AMOUNT = 3


class ScreenStepError(Exception):
    """모델이 다음 동작을 쓸 수 있는 모양으로 고르지 못했을 때의 오류."""

    def __init__(self, reason: str, *, shape: str = "") -> None:
        """
        @param reason: 쓸 수 없는 까닭(모델에 다시 물을 때와 사용자에게 보일 때 씀)
        @param shape: 로그에만 남길 답의 모양(글의 길이와 끝난 까닭). 화면의 내용은 넣지 않습니다.
        """
        super().__init__(reason)
        self.reason = reason
        self.shape = shape


@dataclass(frozen=True)
class ElementLine:
    """
    모델에 적어 줄 화면 요소 하나.

    @param number: 번호
    @param kind: 종류를 사람이 읽는 말로 적은 것(단추, 입력 칸 등)
    @param name: 이름
    @param is_enabled: 지금 쓸 수 있는지
    """

    number: int
    kind: str
    name: str
    is_enabled: bool = True


@dataclass(frozen=True)
class ScreenView:
    """
    모델에 보일 지금 화면.

    @param storage_key: 그림의 저장 키
    @param image_url: 엔진에 넘길 그림의 데이터 주소
    @param image_width: 그림의 너비(화소)
    @param image_height: 그림의 높이(화소)
    @param window: 찍은 창의 제목. 모르면 None
    @param elements: 화면 요소의 목록
    @param elements_cut: 요소가 더 있는데 줄였는지
    """

    storage_key: str
    image_url: str
    image_width: int
    image_height: int
    window: str | None = None
    elements: tuple[ElementLine, ...] = ()
    elements_cut: bool = False


@dataclass(frozen=True)
class PastStep:
    """
    이미 한 동작 하나.

    @param action: 무엇을 했는지 사람이 읽는 말
    @param result: 어떻게 됐는지
    """

    action: str
    result: str


@dataclass(frozen=True)
class ScreenStep:
    """
    모델이 고른 다음 동작.

    @param kind: 동작의 종류
    @param element: 가리킨 요소의 번호. 자리로 가리켰거나 가리키지 않았으면 None
    @param x: 그림 위의 가로 자리. 요소로 가리켰거나 가리키지 않았으면 None
    @param y: 그림 위의 세로 자리
    @param notches: 굴릴 칸 수. 양수는 위로, 음수는 아래로
    @param keys: 누를 키. 마지막 하나만 보통 키입니다.
    @param text: 적을 글
    @param note: done의 결과나 fail의 까닭
    @param times: 누르기를 연달아 할 횟수(누르기에만 씀)
    """

    kind: StepKind
    element: int | None = None
    x: int | None = None
    y: int | None = None
    notches: int = 0
    keys: tuple[str, ...] = ()
    text: str = ""
    note: str = ""
    times: int = 1


def _integer(arguments: Mapping[str, Any], field: str) -> int | None:
    """인자에서 정수 하나를 읽습니다. 없으면 None."""
    value = arguments.get(field)
    if value is None or value == "":
        return None
    if isinstance(value, bool):
        raise ScreenStepError(_BAD_NUMBER.format(field=field))
    try:
        return int(value)
    except (TypeError, ValueError) as error:
        raise ScreenStepError(_BAD_NUMBER.format(field=field)) from error


def _target(
    arguments: Mapping[str, Any], *, required: bool
) -> tuple[int | None, int | None, int | None]:
    """가리킨 요소의 번호나 자리를 읽습니다. 번호가 있으면 자리는 버립니다."""
    element = _integer(arguments, "element")
    if element is not None:
        return element, None, None
    x = _integer(arguments, "x")
    y = _integer(arguments, "y")
    if x is not None and y is not None:
        return None, x, y
    if required:
        raise ScreenStepError(_NO_TARGET)
    return None, None, None


def parse_step(name: str, arguments: Mapping[str, Any]) -> ScreenStep:
    """
    모델이 부른 도구와 인자를 다음 동작으로 옮깁니다.

    @param name: 도구의 이름
    @param arguments: 인자
    @raises ScreenStepError: 없는 도구이거나 꼭 있어야 하는 인자가 없을 때
    """
    try:
        kind = StepKind(name)
    except ValueError as error:
        raise ScreenStepError(_UNKNOWN_ACTION.format(name=name)) from error

    if kind in _POINTING_KINDS:
        element, x, y = _target(arguments, required=True)
        times = 1
        if kind is StepKind.CLICK:
            times = max(1, min(CLICK_TIMES_MAX, _integer(arguments, "times") or 1))
        return ScreenStep(kind=kind, element=element, x=x, y=y, times=times)
    if kind is StepKind.SCROLL:
        element, x, y = _target(arguments, required=False)
        direction = str(arguments.get("direction") or "down").strip().lower()
        if direction not in ("up", "down"):
            raise ScreenStepError(_BAD_DIRECTION)
        amount = _integer(arguments, "amount") or _DEFAULT_SCROLL_AMOUNT
        amount = max(1, min(SCROLL_AMOUNT_MAX, amount))
        notches = amount if direction == "up" else -amount
        return ScreenStep(kind=kind, element=element, x=x, y=y, notches=notches)
    if kind is StepKind.PRESS_KEYS:
        raw = str(arguments.get("keys") or "")
        keys = tuple(key.strip().lower() for key in raw.split(_KEY_SEPARATOR) if key.strip())
        if not keys:
            raise ScreenStepError(_NO_KEYS)
        return ScreenStep(kind=kind, keys=keys)
    if kind is StepKind.TYPE_TEXT:
        text = str(arguments.get("text") or "")
        if not text.strip():
            raise ScreenStepError(_NO_TEXT)
        return ScreenStep(kind=kind, text=text)
    if kind is StepKind.DONE:
        return ScreenStep(kind=kind, note=str(arguments.get("summary") or "").strip())
    if kind is StepKind.FAIL:
        return ScreenStep(kind=kind, note=str(arguments.get("reason") or "").strip())
    return ScreenStep(kind=kind)


def describe_view(
    *, goal: str, view: ScreenView, past: Sequence[PastStep], skipped: int, steps_left: int
) -> str:
    """
    그림 뒤에 붙일 글을 만듭니다(목표, 찍은 창, 요소 목록, 한 동작, 남은 동작 수).

    @param goal: 이룰 목표
    @param view: 지금 화면
    @param past: 최근에 한 동작(오래된 것부터)
    @param skipped: 그보다 앞서 했지만 줄인 동작의 수
    @param steps_left: 이번을 넣어 남은 동작 수
    """
    lines = [_GOAL_LINE.format(goal=goal.strip())]
    if view.window:
        lines.append(_WINDOW_LINE.format(window=view.window))
    lines.append(_SIZE_LINE.format(width=view.image_width, height=view.image_height))

    # 화면 요소: 번호, 종류, 이름.
    lines.append(_ELEMENTS_HEADING)
    if not view.elements:
        lines.append(_NO_ELEMENTS)
    for element in view.elements:
        line = _ELEMENT_LINE.format(number=element.number, kind=element.kind, name=element.name)
        lines.append(line if element.is_enabled else line + _ELEMENT_DISABLED)
    if view.elements_cut:
        lines.append(_ELEMENTS_CUT)

    # 지금까지 한 동작과 그 결과.
    lines.append(_PAST_HEADING)
    if not past and skipped == 0:
        lines.append(_NO_PAST)
    if skipped > 0:
        lines.append(_PAST_SKIPPED.format(count=skipped))
    for offset, step in enumerate(past):
        order = skipped + offset + 1
        lines.append(_PAST_LINE.format(order=order, action=step.action, result=step.result))
    if steps_left > 0:
        lines.append(_STEPS_LEFT_LINE.format(count=steps_left))
    else:
        lines.append(_NO_STEPS_LEFT_LINE)
    return "\n".join(lines)


class ScreenOperator:
    """
    화면 조작의 한 걸음을 정하는 호출.

    @param engine: 그림을 받는 추론 엔진
    @param prompt: 화면 조작용 지시문(조각 `screen_control`)
    @param max_tokens: 답의 최대 토큰 수
    @param recent_steps: 모델에 보일 최근 동작의 수
    """

    def __init__(
        self, *, engine: ChatEngine, prompt: str, max_tokens: int, recent_steps: int
    ) -> None:
        self._engine = engine
        self._prompt = prompt
        self._max_tokens = max_tokens
        self._recent_steps = recent_steps

    @property
    def can_see(self) -> bool:
        """이 자리의 모델이 그림을 받는지."""
        return self._engine.profile.supports_images

    @property
    def long_side(self) -> int:
        """모델 프로필이 권하는 그림의 긴 변(화소). 정해 두지 않았으면 0."""
        return self._engine.profile.image.recommended_long_side

    async def decide(
        self, *, goal: str, view: ScreenView, past: Sequence[PastStep], steps_left: int
    ) -> ScreenStep:
        """
        지금 화면을 보이고 다음 동작 하나를 받습니다.

        @param goal: 이룰 목표
        @param view: 지금 화면
        @param past: 지금까지 한 동작(오래된 것부터). 최근 몇 개만 보입니다.
        @param steps_left: 이번을 넣어 남은 동작 수
        @raises ScreenStepError: 다시 물어도 모델이 동작을 고르지 못했을 때
        @raises EngineError: 엔진이 답하지 못했을 때
        """
        # 1) 최근 동작만 남깁니다.
        recent = list(past[-self._recent_steps :]) if self._recent_steps > 0 else []
        skipped = len(past) - len(recent)
        text = describe_view(
            goal=goal, view=view, past=recent, skipped=skipped, steps_left=steps_left
        )

        # 2) 묻습니다. 답을 쓸 수 없으면 까닭을 붙여 한 번 더 묻습니다.
        reason = ""
        shape = ""
        for _attempt in range(_FORMAT_RETRIES + 1):
            asked = text if not reason else f"{text}\n{_RETRY_NOTICE.format(reason=reason)}"
            try:
                return await self._ask(asked, view)
            except ScreenStepError as error:
                reason, shape = error.reason, error.shape
        raise ScreenStepError(reason, shape=shape)

    async def _ask(self, text: str, view: ScreenView) -> ScreenStep:
        """모델을 한 번 불러 도구 호출 하나를 동작으로 옮깁니다."""
        message = user_message(text, images=(ImagePart(storage_key=view.storage_key),))
        generation = self._engine.profile.generation.merged_with(
            GenerationDefaults(temperature=_CONTROL_TEMPERATURE, max_tokens=self._max_tokens)
        )
        request = ChatRequest(
            messages=(system_message(self._prompt), message),
            tools=SCREEN_ACTION_TOOLS,
            generation=generation,
            image_urls={view.storage_key: view.image_url},
            # 답은 늘 동작 하나(끝냄과 못 함도 도구)라, 엔진이 출력을 도구 호출로 묶게 합니다. 작은 모델은
            # 그러지 않으면 "type_text 12"처럼 도구 이름을 글로 적고 끝내곤 합니다.
            require_tool=self._engine.profile.can_require_tool,
        )

        # 도구 호출의 조각만 모읍니다. 글과 추론 내용은 쓰지 않고, 길이와 끝난 까닭만 봅니다.
        accumulator = ToolCallAccumulator()
        text_length = 0
        finish = "?"
        async with aclosing(self._engine.stream_chat(request)) as stream:
            async for event in stream:
                if isinstance(event, ToolCallDelta):
                    accumulator.add(event)
                elif isinstance(event, TextDelta):
                    text_length += len(event.text)
                elif isinstance(event, Finished):
                    finish = str(event.reason)
        try:
            calls = accumulator.build()
        except ToolCallFormatError as error:
            raise ScreenStepError(str(error)) from error
        if not calls:
            raise ScreenStepError(
                _NO_CALL, shape=_NO_CALL_SHAPE.format(length=text_length, finish=finish)
            )
        if len(calls) > 1:
            raise ScreenStepError(_MANY_CALLS)
        return parse_step(calls[0].name, calls[0].arguments)
