"""
@file screen_operation_service.py
@description service 계층(SVC-BLT-08) — 화면을 보며 마우스와 키보드로 한 동작씩 수행하는 되풀이입니다(PC-06).
@module backend.app.services.screen_operation_service

한 걸음은 "화면을 찍음 → 모델이 동작 하나를 고름 → 호스트 에이전트가 수행 → 화면이 바뀌기를 기다림"입니다.
- 동작 수에 한도가 있습니다. 넘으면 멈추고 보고합니다.
- 동작 하나라도 하지 못하면 거기서 멈추고 보고합니다. 다른 길을 찾아 이어 가지 않습니다.
- 시작할 때 맨 앞에 있던 프로그램만 다룹니다. 다른 프로그램의 창이 앞에 나오면 멈춥니다.
  다룰 프로그램을 정해 주면 그 창을 먼저 맨 앞으로 가져온 뒤 시작합니다. 사용자가 프라이데이에게 말을
  거는 동안에는 다른 창(대화하던 창)이 맨 앞에 있기 쉬워, 그 창을 잘못 다루지 않게 합니다.
- 브라우저처럼 설정에 막아 둔 프로그램은 다루지 않습니다(웹 도구의 등급을 비켜 가지 않게).
"""

import asyncio
import logging
import re
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from enum import StrEnum

from pydantic import ValidationError

from backend.app.services.host_control_service import HostControlError, HostControlService
from backend.app.services.operating_mark_service import OperatingMarkService
from backend.app.services.screen_service import (
    ScreenError,
    ScreenService,
    ScreenShot,
    explain_model_failure,
)
from harness.engines.errors import EngineError
from harness.loop.screen_operator import (
    CLICK_TIMES_MAX,
    ElementLine,
    PastStep,
    ScreenOperator,
    ScreenStep,
    ScreenStepError,
    ScreenView,
    StepKind,
)
from shared.config.settings import ScreenSettings
from shared.protocol.host_control import (
    COMMAND_APPS_FOCUS,
    AppActionData,
    AppActionStatus,
    AppNameArguments,
    ScreenRect,
)
from shared.protocol.host_input import (
    COMMAND_INPUT_ACT,
    InputActArguments,
    InputActData,
    InputActionKind,
    ScreenPoint,
)
from shared.protocol.host_screen import ElementKind, ScreenElement

logger = logging.getLogger(__name__)

# 화면 요소의 종류를 모델과 사용자에게 보일 말.
_KIND_LABELS: dict[ElementKind, str] = {
    ElementKind.BUTTON: "단추",
    ElementKind.MENU_ITEM: "메뉴",
    ElementKind.INPUT: "입력 칸",
    ElementKind.CHECKBOX: "체크 상자",
    ElementKind.RADIO: "선택 단추",
    ElementKind.COMBO_BOX: "고르는 상자",
    ElementKind.LINK: "링크",
    ElementKind.TAB: "탭",
    ElementKind.LIST_ITEM: "목록의 항목",
    ElementKind.TREE_ITEM: "폴더 목록의 항목",
    ElementKind.SLIDER: "조절 막대",
    ElementKind.TEXT: "글자",
}
_INPUT_KINDS: dict[StepKind, InputActionKind] = {
    StepKind.CLICK: InputActionKind.CLICK,
    StepKind.DOUBLE_CLICK: InputActionKind.DOUBLE_CLICK,
    StepKind.RIGHT_CLICK: InputActionKind.RIGHT_CLICK,
    StepKind.HOVER: InputActionKind.HOVER,
    StepKind.SCROLL: InputActionKind.SCROLL,
    StepKind.PRESS_KEYS: InputActionKind.KEYS,
    StepKind.TYPE_TEXT: InputActionKind.TYPE,
}
_POINTER_VERBS: dict[StepKind, str] = {
    StepKind.CLICK: "누름",
    StepKind.DOUBLE_CLICK: "두 번 누름",
    StepKind.RIGHT_CLICK: "오른쪽 버튼으로 누름",
    StepKind.HOVER: "마우스를 올림",
}
_TEXT_PREVIEW_CHARACTERS = 40

_ELEMENT_TARGET = '{number}번 {kind} "{name}"'
_POINT_TARGET = "그림의 자리 ({x}, {y})"
_POINTER_ACTION = "{target}: {verb}"
_REPEATED_ACTION = "{target}: {times}번 {verb}"
# 연달아 누를 때 누르기 사이의 쉼(초). 두 번 누르기로 읽히지 않을 만큼만 띄웁니다.
_REPEAT_PAUSE_SECONDS = 0.12
_SCROLL_ACTION = "{direction}로 {amount}칸 굴림"
_KEYS_ACTION = "{keys} 키를 누름"
_TYPE_ACTION = '글을 적음: "{text}"'
_WAIT_ACTION = "화면이 바뀌기를 기다림"
_PERFORMED = "했습니다"
_REFUSED_RESULT = "하지 않았습니다: {detail} 다른 요소나 자리를 고르세요."
# 거른 동작이 이만큼 이어지면 멈춥니다. 한 번은 까닭을 알려 다시 고르게 합니다.
_MAX_REFUSALS_IN_A_ROW = 2
_REPEAT_SKIPPED = "하지 않았습니다: 바로 앞에서 같은 곳을 이미 {times}번 연달아 눌렀습니다. 목표의 횟수만큼 눌렀으면 done을 부르세요."
_WAITED = "기다렸습니다"
# 실제로 한 동작의 결과. 거르거나 하지 않은 동작은 "하지 않았습니다"로 적습니다.
_DONE_RESULTS = frozenset({_PERFORMED, _WAITED})

_NO_ELEMENT = "화면 요소에 {number}번이 없습니다."
_AD_ELEMENT = "{number}번은 광고라 누르지 않습니다. 목표에 맞는 다른 요소나 자리를 고르세요."
# 광고로 보는 요소의 이름. 다른 낱말에 붙어 있지 않은 "광고", "스폰서", "Sponsored", "Advertisement",
# 그리고 이름 전체가 "AD"인 것. 카카오톡처럼 목록이 UI 자동화로 드러나지 않는 프로그램에서는 광고만
# 이름이 있는 요소로 보여, 작은 모델이 그것을 눌러 브라우저를 열곤 했습니다.
_AD_NAME = re.compile(
    r"(?<![가-힣A-Za-z])(광고|스폰서|sponsored|advertisement)(?![가-힣A-Za-z])|^\s*ad\s*$",
    re.IGNORECASE,
)
_ELEMENT_DISABLED = "{number}번 요소는 지금 쓸 수 없습니다."
_POINT_OUTSIDE = "그림의 밖({x}, {y})을 가리켰습니다."
_BAD_KEYS = "누를 수 없는 키입니다: {keys}"
_BAD_ACTION = "할 수 없는 동작입니다."
_OTHER_APP = "다른 프로그램({name})의 창이 앞에 나와 멈췄습니다. 다루기로 한 것은 {first}입니다."
_MODEL_FAILED = "모델이 다음 동작을 정하지 못해 멈췄습니다."
_MODEL_UNCLEAR = "모델이 다음 동작을 고르지 못해 멈췄습니다({reason})."
_STEP_FAILED = "{action}: 하지 못했습니다. {detail}"
_LIMIT_REACHED = "동작을 {count}번 했지만 목표를 이뤘는지 확인하지 못해 멈췄습니다."
_DONE_WITHOUT_NOTE = "목표를 이뤘다고 봤습니다."
_FAIL_WITHOUT_NOTE = "할 수 없다고 봤습니다."
_UNKNOWN_APP = "알 수 없는 프로그램"
_BLOCKED_APP = "{name}의 창은 화면 조작으로 다루지 않습니다. 웹 페이지는 웹 도구로 다뤄야 합니다."
_APP_NOT_RUNNING = (
    "{app}의 창을 찾지 못해 시작하지 않았습니다. 실행 중이 아니면 open_program으로 먼저 실행합니다."
)
_APP_AMBIGUOUS = (
    "{app}에 맞는 프로그램이 여럿이라 시작하지 않았습니다: {candidates}. 하나를 골라 다시 부릅니다."
)
_FOCUS_FAILED = "{app}의 창을 맨 앞으로 가져오지 못해 시작하지 않았습니다. {detail}"
_EXECUTABLE_SUFFIX = ".exe"


class StopKind(StrEnum):
    """화면 조작이 목표를 이루지 못하고 멈춘 까닭의 종류. 사용자에게 알릴 말을 고르는 데 씁니다."""

    # 도중에 화면을 찍지 못했습니다.
    SCREEN = "screen"
    # 다른 프로그램의 창이 앞에 나왔습니다.
    OTHER_APP = "other_app"
    # 모델이 다음 동작을 정하지 못했습니다(답하지 못했거나 쓸 수 없는 답).
    MODEL = "model"
    # 모델이 할 수 없는 일로 봤습니다.
    GAVE_UP = "gave_up"
    # 모델이 고른 동작을 이어서 할 수 없었습니다(없는 번호, 그림의 밖).
    REFUSED = "refused"
    # 호스트 에이전트가 동작을 하지 못했습니다.
    ACTION_FAILED = "action_failed"
    # 동작 수의 한도에 닿았지만 목표를 이뤘는지 확인하지 못했습니다.
    LIMIT = "limit"


class _StepRefusedError(Exception):
    """모델이 고른 동작을 수행할 수 없을 때의 오류(없는 번호, 그림의 밖, 누를 수 없는 키)."""

    def __init__(self, detail: str) -> None:
        super().__init__(detail)
        self.detail = detail


@dataclass(frozen=True)
class ScreenOperation:
    """
    화면 조작 한 번의 결과.

    @param succeeded: 모델이 목표를 이뤘다고 봤는지
    @param summary: 이룬 결과나 멈춘 까닭
    @param steps: 한 동작과 그 결과(차례대로)
    @param app_name: 다룬 프로그램의 이름. 모르면 None
    @param window_title: 다룬 창의 제목. 모르면 None
    @param rect: 마지막으로 찍은 자리. 찍지 못했으면 None
    @param performed: 실제로 한 동작의 수. 거르거나 하지 않은 동작은 넣지 않습니다.
    @param stop: 멈춘 까닭의 종류. 목표를 이뤘으면 None
    """

    succeeded: bool
    summary: str
    steps: tuple[PastStep, ...]
    app_name: str | None = None
    window_title: str | None = None
    rect: ScreenRect | None = None
    performed: int = 0
    stop: StopKind | None = None


@dataclass(frozen=True)
class _Planned:
    """
    수행할 동작 하나.

    @param action: 무엇을 하는지 사람이 읽는 말
    @param arguments: 호스트 에이전트에 보낼 인자. 기다리기만 하면 None
    @param times: 같은 동작을 연달아 할 횟수
    """

    action: str
    arguments: InputActArguments | None
    times: int = 1


def is_ad(element: ScreenElement) -> bool:
    """이름으로 보아 광고인 요소인지 봅니다. 화면 조작은 광고를 보이지도 누르지도 않습니다."""
    return bool(_AD_NAME.search(element.name))


def to_view(shot: ScreenShot) -> ScreenView:
    """
    찍은 화면을 모델에 보일 모양으로 옮깁니다. 광고인 요소는 빼고 보입니다.

    @param shot: 찍은 화면
    """
    data = shot.data
    elements = tuple(
        ElementLine(
            number=element.number,
            kind=_KIND_LABELS[element.kind],
            name=element.name,
            is_enabled=element.is_enabled,
        )
        for element in data.elements
        if not is_ad(element)
    )
    return ScreenView(
        storage_key=shot.storage_key,
        image_url=shot.image_url,
        image_width=data.image_width,
        image_height=data.image_height,
        window=data.window_title or data.app_name,
        elements=elements,
        elements_cut=data.elements_cut,
    )


def to_screen_point(x: int, y: int, shot: ScreenShot) -> ScreenPoint:
    """
    그림 위의 자리를 화면 위의 자리로 옮깁니다.

    @param x: 그림 위의 가로 자리(화소)
    @param y: 그림 위의 세로 자리(화소)
    @param shot: 그 그림을 찍은 화면
    @raises _StepRefusedError: 그림의 밖일 때
    """
    data = shot.data
    is_inside = 0 <= x < data.image_width and 0 <= y < data.image_height
    if not is_inside:
        raise _StepRefusedError(_POINT_OUTSIDE.format(x=x, y=y))
    # 그림의 화소 하나의 가운데를 화면의 자리로 옮깁니다.
    screen_x = data.rect.left + int((x + 0.5) * data.rect.width / data.image_width)
    screen_y = data.rect.top + int((y + 0.5) * data.rect.height / data.image_height)
    return ScreenPoint(x=screen_x, y=screen_y)


def _center(rect: ScreenRect) -> ScreenPoint:
    return ScreenPoint(x=rect.left + rect.width // 2, y=rect.top + rect.height // 2)


def _find_element(number: int, shot: ScreenShot) -> ScreenElement:
    for element in shot.data.elements:
        if element.number == number:
            return element
    raise _StepRefusedError(_NO_ELEMENT.format(number=number))


def _aim(step: ScreenStep, shot: ScreenShot) -> tuple[ScreenPoint | None, str | None]:
    """모델이 가리킨 곳을 화면 위의 자리와, 사람이 읽는 말로 옮깁니다. 가리키지 않았으면 둘 다 None."""
    if step.element is not None:
        element = _find_element(step.element, shot)
        if is_ad(element):
            raise _StepRefusedError(_AD_ELEMENT.format(number=element.number))
        if not element.is_enabled:
            raise _StepRefusedError(_ELEMENT_DISABLED.format(number=element.number))
        target = _ELEMENT_TARGET.format(
            number=element.number, kind=_KIND_LABELS[element.kind], name=element.name
        )
        return _center(element.rect), target
    if step.x is not None and step.y is not None:
        point = to_screen_point(step.x, step.y, shot)
        return point, _POINT_TARGET.format(x=step.x, y=step.y)
    return None, None


def _refused_action(step: ScreenStep) -> str:
    """거른 동작을 모델에 돌려줄 말로 적습니다(예: "7번 요소에 click")."""
    if step.element is not None:
        return f"{step.element}번 요소에 {step.kind.value}"
    if step.x is not None:
        return f"그림의 ({step.x}, {step.y})에 {step.kind.value}"
    return step.kind.value


def _presses_again(step: ScreenStep, repeated: tuple[ScreenStep, int]) -> bool:
    """
    바로 앞에서 연달아 누른 곳을 또 누르려는 것인지 봅니다.

    한 번에 누를 수 있는 최대 횟수를 채운 뒤에 이어 누르는 것(예: 50번 = 30번 + 20번)은 막지 않습니다.
    """
    before, times = repeated
    if step.kind is not StepKind.CLICK or times >= CLICK_TIMES_MAX:
        return False
    if step.element is not None:
        return step.element == before.element
    return step.x is not None and (step.x, step.y) == (before.x, before.y)


def plan_step(step: ScreenStep, shot: ScreenShot) -> _Planned:
    """
    모델이 고른 동작을 호스트 에이전트에 보낼 모양으로 옮깁니다.

    @param step: 모델이 고른 동작(끝내기와 그만두기는 넘기지 않습니다)
    @param shot: 모델이 본 화면
    @raises _StepRefusedError: 수행할 수 없는 동작일 때
    """
    kind = step.kind
    if kind is StepKind.WAIT:
        return _Planned(action=_WAIT_ACTION, arguments=None)
    input_kind = _INPUT_KINDS.get(kind)
    if input_kind is None:
        raise _StepRefusedError(_BAD_ACTION)
    bounds = shot.data.rect

    try:
        # 1) 키와 글은 지금 쓰는 창이 받습니다.
        if kind is StepKind.PRESS_KEYS:
            keys = "+".join(step.keys)
            arguments = InputActArguments(kind=input_kind, keys=list(step.keys))
            return _Planned(action=_KEYS_ACTION.format(keys=keys), arguments=arguments)
        if kind is StepKind.TYPE_TEXT:
            preview = step.text[:_TEXT_PREVIEW_CHARACTERS]
            arguments = InputActArguments(kind=input_kind, text=step.text)
            return _Planned(action=_TYPE_ACTION.format(text=preview), arguments=arguments)

        # 2) 마우스 동작은 가리킨 곳을 화면 위의 자리로 옮깁니다.
        point, target = _aim(step, shot)
        if kind is StepKind.SCROLL:
            direction = "위" if step.notches > 0 else "아래"
            action = _SCROLL_ACTION.format(direction=direction, amount=abs(step.notches))
            arguments = InputActArguments(
                kind=input_kind, point=point or _center(bounds), bounds=bounds, notches=step.notches
            )
            return _Planned(action=action, arguments=arguments)
        if point is None or target is None:
            raise _StepRefusedError(_BAD_ACTION)
        verb = _POINTER_VERBS[kind]
        if step.times > 1:
            action = _REPEATED_ACTION.format(target=target, times=step.times, verb=verb)
        else:
            action = _POINTER_ACTION.format(target=target, verb=verb)
        arguments = InputActArguments(kind=input_kind, point=point, bounds=bounds)
        return _Planned(action=action, arguments=arguments, times=step.times)
    except ValidationError as error:
        if kind is StepKind.PRESS_KEYS:
            raise _StepRefusedError(_BAD_KEYS.format(keys="+".join(step.keys))) from error
        raise _StepRefusedError(_BAD_ACTION) from error


class ScreenOperationService:
    """화면을 보며 한 동작씩 수행하는 서비스."""

    def __init__(
        self,
        *,
        screen: ScreenService,
        host: HostControlService,
        settings: ScreenSettings,
        marks: OperatingMarkService | None = None,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        """
        @param screen: 화면을 찍고 모델을 내주는 서비스
        @param host: 호스트 에이전트에 명령을 보내는 서비스
        @param settings: 화면 보기와 화면 조작의 한도
        @param marks: 조작 중인 창의 표시. 주면 조작하는 동안 그 창에 "조작 중" 표시를 그리고 끝나면 지웁니다.
        @param sleep: 화면이 바뀌기를 기다리는 함수(테스트에서 바꿔 끼움)
        """
        self._screen = screen
        self._host = host
        self._settings = settings
        self._marks = marks
        self._sleep = sleep
        self._blocked = frozenset(app_key(name) for name in settings.blocked_apps)

    async def operate(self, goal: str, app: str | None = None) -> ScreenOperation:
        """
        목표를 이룰 때까지 화면을 보며 한 동작씩 수행합니다. 하는 동안 그 창에 "조작 중" 표시를 그립니다.

        @param goal: 이룰 목표
        @param app: 다룰 프로그램의 이름. 주면 그 창을 먼저 맨 앞으로 가져옵니다. 없으면 지금 맨 앞의 창
        @returns: 이룬 결과나 멈춘 까닭, 한 동작의 목록
        @raises ScreenError: 화면을 볼 모델이 없거나, 다룰 프로그램을 앞으로 가져오지 못했거나, 첫 화면을
            찍지 못했거나, 다루지 않는 프로그램일 때
        """
        try:
            return await self._operate(goal, app)
        finally:
            # 끝났거나 멈췄으면 표시를 바로 지웁니다. 끝난 뒤에 남아 있으면 아직 조작하는 줄로 보입니다.
            if self._marks is not None:
                self._marks.clear()

    def _mark(self, shot: ScreenShot) -> None:
        """찍은 창에 "조작 중" 표시를 그립니다. 창이 움직였으면 새 자리로 옮깁니다."""
        if self._marks is not None:
            name = shot.data.app_name or shot.data.window_title or _UNKNOWN_APP
            self._marks.hold(name, shot.data.rect)

    async def _operate(self, goal: str, app: str | None) -> ScreenOperation:
        """`operate`의 본문. 표시를 지우는 일은 부르는 쪽이 맡습니다."""
        # 1) 볼 수 있는 모델인지 먼저 봅니다(볼 수 없으면 아무것도 건드리지 않습니다).
        operator = await self._screen.operator()
        if app is not None:
            await self._bring_to_front(app)
        steps: list[PastStep] = []
        # 바로 앞에서 연달아 누른 곳과 횟수. 작은 모델이 늘어선 글자를 세지 못해 같은 곳을 또 누르곤 합니다.
        repeated: tuple[ScreenStep, int] | None = None
        # 이어서 거른 동작의 수. 작은 모델은 쓸 수 없는 요소를 가끔 고르므로 한 번은 다시 고르게 합니다.
        refusals = 0
        first: ScreenShot | None = None
        last: ScreenShot | None = None

        def stopped(summary: str, *, cause: str, stop: StopKind | None) -> ScreenOperation:
            # 화면의 내용은 적지 않고, 멈춘 까닭의 종류와 한 동작의 수만 남깁니다(나중에 까닭을 찾게).
            # stop이 None이면 목표를 이뤘다고 본 것입니다.
            logger.info("화면 조작을 마침: %s, 동작 %d번", cause, len(steps))
            shown = last or first
            return ScreenOperation(
                succeeded=stop is None,
                summary=summary,
                steps=tuple(steps),
                app_name=first.data.app_name if first else None,
                window_title=shown.data.window_title if shown else None,
                rect=shown.data.rect if shown else None,
                performed=sum(1 for step in steps if step.result in _DONE_RESULTS),
                stop=stop,
            )

        for done in range(self._settings.max_actions):
            # 2) 지금 화면을 찍습니다. 첫 화면을 찍지 못하면 시작도 못 한 것입니다.
            try:
                shot = await self._screen.shoot(long_side=operator.long_side, with_elements=True)
            except ScreenError as error:
                if first is None:
                    raise
                return stopped(error.detail, cause="화면을 찍지 못함", stop=StopKind.SCREEN)
            if first is None:
                if app_key(shot.data.app_name) in self._blocked:
                    name = shot.data.app_name or _UNKNOWN_APP
                    raise ScreenError(_BLOCKED_APP.format(name=name))
                first = shot
            elif not _same_app(first, shot):
                name = shot.data.app_name or _UNKNOWN_APP
                return stopped(
                    _OTHER_APP.format(name=name, first=first.data.app_name or _UNKNOWN_APP),
                    cause="다른 프로그램의 창이 앞에 옴",
                    stop=StopKind.OTHER_APP,
                )
            last = shot
            self._mark(shot)

            # 3) 모델이 다음 동작 하나를 고릅니다.
            try:
                step = await operator.decide(
                    goal=goal,
                    view=to_view(shot),
                    past=steps,
                    steps_left=self._settings.max_actions - done,
                )
            except ScreenStepError as error:
                return stopped(
                    _MODEL_UNCLEAR.format(reason=error.reason),
                    cause=f"모델의 답을 쓸 수 없음({error.reason}; {error.shape})",
                    stop=StopKind.MODEL,
                )
            except EngineError as error:
                logger.warning("화면 조작의 모델이 답하지 못했습니다: %s", type(error).__name__)
                return stopped(
                    explain_model_failure(_MODEL_FAILED, error),
                    cause="모델이 답하지 못함",
                    stop=StopKind.MODEL,
                )
            if step.kind is StepKind.DONE:
                return stopped(step.note or _DONE_WITHOUT_NOTE, cause="모델이 끝냄", stop=None)
            if step.kind is StepKind.FAIL:
                return stopped(
                    step.note or _FAIL_WITHOUT_NOTE,
                    cause="모델이 할 수 없다고 함",
                    stop=StopKind.GAVE_UP,
                )

            # 4) 수행합니다. 거른 동작은 까닭을 알려 다시 고르게 하고, 이어서 거르면 멈춥니다.
            try:
                planned = plan_step(step, shot)
            except _StepRefusedError as error:
                refusals += 1
                if refusals >= _MAX_REFUSALS_IN_A_ROW:
                    return stopped(
                        error.detail,
                        cause=f"동작을 거름({step.kind}: {error.detail})",
                        stop=StopKind.REFUSED,
                    )
                result = _REFUSED_RESULT.format(detail=error.detail)
                steps.append(PastStep(action=_refused_action(step), result=result))
                continue
            refusals = 0
            if repeated is not None and _presses_again(step, repeated):
                steps.append(
                    PastStep(
                        action=planned.action, result=_REPEAT_SKIPPED.format(times=repeated[1])
                    )
                )
                repeated = None
                await self._sleep(self._settings.settle_seconds)
                continue
            repeated = (step, planned.times) if planned.times > 1 else None
            if planned.arguments is None:
                steps.append(PastStep(action=planned.action, result=_WAITED))
            else:
                try:
                    for order in range(planned.times):
                        if order > 0:
                            await self._sleep(_REPEAT_PAUSE_SECONDS)
                        await self._host.run(
                            COMMAND_INPUT_ACT,
                            planned.arguments,
                            InputActData,
                            timeout_seconds=self._settings.action_timeout_seconds,
                        )
                except HostControlError as error:
                    return stopped(
                        _STEP_FAILED.format(action=planned.action, detail=error.detail),
                        cause=f"호스트가 동작을 하지 못함({step.kind}: {error.detail})",
                        stop=StopKind.ACTION_FAILED,
                    )
                steps.append(PastStep(action=planned.action, result=_PERFORMED))

            # 5) 화면이 바뀌기를 기다립니다.
            await self._sleep(self._settings.settle_seconds)

        # 6) 한도에 닿았습니다. 마지막 동작으로 목표를 이뤘는지 한 번만 더 봅니다(동작은 더 하지 않습니다).
        #    이것이 없으면 열 번째 동작으로 목표를 이뤄도 확인할 차례가 없어 멈춘 것으로 알렸습니다.
        note = await self._check_after_limit(operator, goal, steps, first)
        if note is not None:
            return stopped(note, cause="모델이 끝냄(한도에서 확인)", stop=None)
        return stopped(
            _LIMIT_REACHED.format(count=self._settings.max_actions),
            cause="동작 수의 한도",
            stop=StopKind.LIMIT,
        )

    async def _check_after_limit(
        self, operator: ScreenOperator, goal: str, steps: list[PastStep], first: ScreenShot | None
    ) -> str | None:
        """
        동작 수의 한도에 닿은 뒤 화면을 한 번 더 찍어 모델에 목표를 이뤘는지 묻습니다.

        @returns: 이뤘다고 하면 그림에서 확인한 결과, 아니거나 묻지 못했으면 None
        """
        try:
            shot = await self._screen.shoot(long_side=operator.long_side, with_elements=True)
            if first is not None and not _same_app(first, shot):
                return None
            step = await operator.decide(goal=goal, view=to_view(shot), past=steps, steps_left=0)
        except (ScreenError, ScreenStepError, EngineError):
            return None
        if step.kind is StepKind.DONE:
            return step.note or _DONE_WITHOUT_NOTE
        return None

    async def _bring_to_front(self, app: str) -> None:
        """
        다룰 프로그램의 창을 맨 앞으로 가져오고, 화면이 바뀌기를 기다립니다.

        @raises ScreenError: 그 프로그램을 찾지 못했거나, 여럿이 맞거나, 가져오지 못했을 때
        """
        try:
            result = await self._host.run(
                COMMAND_APPS_FOCUS,
                AppNameArguments(name=app),
                AppActionData,
                timeout_seconds=self._settings.action_timeout_seconds,
            )
        except HostControlError as error:
            raise ScreenError(_FOCUS_FAILED.format(app=app, detail=error.detail)) from error
        if result.status is AppActionStatus.NOT_FOUND:
            raise ScreenError(_APP_NOT_RUNNING.format(app=app))
        if result.status is AppActionStatus.AMBIGUOUS:
            candidates = ", ".join(result.candidates)
            raise ScreenError(_APP_AMBIGUOUS.format(app=app, candidates=candidates))
        await self._sleep(self._settings.settle_seconds)


def app_key(name: str | None) -> str:
    """프로그램의 이름을 견주기 좋게 줄입니다(크고 작은 글자를 가리지 않고, .exe는 뗌)."""
    key = (name or "").strip().casefold()
    return key.removesuffix(_EXECUTABLE_SUFFIX)


def _same_app(first: ScreenShot, shot: ScreenShot) -> bool:
    """같은 프로그램의 창인지 봅니다. 이름의 크고 작은 글자는 가리지 않습니다."""
    return app_key(first.data.app_name) == app_key(shot.data.app_name)
