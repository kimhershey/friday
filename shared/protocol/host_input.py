"""
@file host_input.py
@description 내부 통신 규약(CMN-PROTO-01) — 백엔드가 호스트 에이전트에 마우스와 키보드 동작 하나를 시키는 메시지입니다(IF-03, HST-CTL-07, PC-06).
@module shared.protocol.host_input

명령을 주고받는 틀(요청, 결과, 그만두기)은 `shared.protocol.host_control`의 것을 그대로 씁니다.
자리는 모두 `ScreenRect`의 좌표계(모든 모니터를 잇는 실제 화소)로 적습니다.
"""

from enum import StrEnum
from typing import Annotated, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from shared.protocol.host_control import TEXT_TYPE_MAX_CHARACTERS, ScreenRect

# 명령 이름.
COMMAND_INPUT_ACT = "input.act"

# 다른 키와 함께 누르고 있는 키.
MODIFIER_KEYS: frozenset[str] = frozenset({"ctrl", "shift", "alt"})
_NAMED_KEYS = (
    "enter",
    "tab",
    "escape",
    "backspace",
    "delete",
    "space",
    "up",
    "down",
    "left",
    "right",
    "home",
    "end",
    "page_up",
    "page_down",
)
_FUNCTION_KEYS = tuple(f"f{number}" for number in range(1, 13))
_LETTER_KEYS = tuple("abcdefghijklmnopqrstuvwxyz")
_DIGIT_KEYS = tuple("0123456789")
# 누를 수 있는 키의 이름. Windows 키는 넣지 않습니다(실행 창과 시스템 단축키로 가는 길).
INPUT_KEYS: frozenset[str] = frozenset(
    (*MODIFIER_KEYS, *_NAMED_KEYS, *_FUNCTION_KEYS, *_LETTER_KEYS, *_DIGIT_KEYS)
)
# 한 번에 함께 누르는 키의 최대 수(예: ctrl+shift+s).
KEY_COMBO_MAX = 4
# 한 번에 굴리는 휠의 최대 칸 수.
WHEEL_NOTCHES_MAX = 30


class _Message(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class PointerButton(StrEnum):
    """마우스의 버튼."""

    LEFT = "left"
    RIGHT = "right"
    MIDDLE = "middle"


class InputActionKind(StrEnum):
    """마우스와 키보드로 하는 동작의 종류."""

    CLICK = "click"
    DOUBLE_CLICK = "double_click"
    RIGHT_CLICK = "right_click"
    # 누르지 않고 마우스만 올려 둡니다(메뉴 펼치기, 풍선 도움말).
    HOVER = "hover"
    SCROLL = "scroll"
    # 키 하나나 함께 누르는 키 묶음(예: enter, ctrl+s).
    KEYS = "keys"
    # 지금 쓰는 창의 커서 자리에 글을 적습니다.
    TYPE = "type"


POINTER_KINDS: frozenset[InputActionKind] = frozenset(
    {
        InputActionKind.CLICK,
        InputActionKind.DOUBLE_CLICK,
        InputActionKind.RIGHT_CLICK,
        InputActionKind.HOVER,
        InputActionKind.SCROLL,
    }
)


class ScreenPoint(_Message):
    """
    화면 위의 자리 하나.

    @param x: 가로 자리
    @param y: 세로 자리
    """

    x: int
    y: int


class InputActArguments(_Message):
    """
    @param kind: 동작의 종류
    @param point: 누르거나, 올려 두거나, 굴릴 자리. 마우스 동작에 꼭 있어야 합니다.
    @param bounds: 다뤄도 되는 자리(승인받은 창을 찍은 자리). 마우스 동작의 자리가 이 밖이면 하지 않습니다.
    @param notches: 휠을 굴릴 칸 수. 양수는 위로, 음수는 아래로
    @param keys: 누를 키. 마지막 하나만 보통 키이고, 그 앞은 함께 누르고 있는 키(ctrl, shift, alt)입니다.
    @param text: 적을 글. 줄바꿈은 보내기나 확인으로 듣는 Enter가 아니라 줄만 바꾸는 키로 넣습니다.
    """

    kind: InputActionKind
    point: ScreenPoint | None = None
    bounds: ScreenRect | None = None
    notches: Annotated[int, Field(ge=-WHEEL_NOTCHES_MAX, le=WHEEL_NOTCHES_MAX)] = 0
    keys: Annotated[list[str], Field(max_length=KEY_COMBO_MAX)] = Field(default_factory=list)
    text: Annotated[str, Field(max_length=TEXT_TYPE_MAX_CHARACTERS)] = ""

    @model_validator(mode="after")
    def _check_kind_fields(self) -> Self:
        """동작의 종류에 꼭 있어야 하는 값이 있는지 확인합니다."""
        if self.kind in POINTER_KINDS and (self.point is None or self.bounds is None):
            raise ValueError("마우스 동작에는 자리와, 다뤄도 되는 자리가 있어야 합니다")
        if self.kind is InputActionKind.SCROLL and self.notches == 0:
            raise ValueError("굴릴 칸 수가 있어야 합니다")
        if self.kind is InputActionKind.KEYS:
            self._check_keys()
        if self.kind is InputActionKind.TYPE and not self.text:
            raise ValueError("적을 글이 있어야 합니다")
        return self

    def _check_keys(self) -> None:
        if not self.keys:
            raise ValueError("누를 키가 있어야 합니다")
        if any(key not in INPUT_KEYS for key in self.keys):
            raise ValueError("누를 수 없는 키가 들어 있습니다")
        if len(set(self.keys)) != len(self.keys):
            raise ValueError("같은 키를 두 번 적었습니다")
        if any(key not in MODIFIER_KEYS for key in self.keys[:-1]):
            raise ValueError("마지막 키의 앞에는 함께 누르는 키만 둘 수 있습니다")
        if self.keys[-1] in MODIFIER_KEYS:
            raise ValueError("함께 누르는 키만으로는 누를 수 없습니다")


class InputActData(_Message):
    """
    동작을 받은 창.

    @param app_name: 프로그램의 이름. 알 수 없으면 None
    @param window_title: 창의 제목. 알 수 없으면 None
    @param rect: 창의 자리. 알 수 없으면 None
    """

    app_name: str | None = None
    window_title: str | None = None
    rect: ScreenRect | None = None
