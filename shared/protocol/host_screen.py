"""
@file host_screen.py
@description 내부 통신 규약(CMN-PROTO-01) — 백엔드가 호스트 에이전트에 화면을 찍고 화면 요소를 읽게 하는 메시지입니다(IF-03, HST-SCR).
@module shared.protocol.host_screen

명령을 주고받는 틀(요청, 결과, 그만두기)은 `shared.protocol.host_control`의 것을 그대로 씁니다.
자리는 모두 `ScreenRect`의 좌표계(모든 모니터를 잇는 실제 화소)로 적습니다.
"""

import base64
from enum import StrEnum
from typing import Annotated

from pydantic import Base64Bytes, BaseModel, ConfigDict, Field

from shared.protocol.host_control import ScreenRect

# 명령 이름.
COMMAND_SCREEN_CAPTURE = "screen.capture"

# 그림 한 장의 최대 크기(바이트). 호스트 에이전트는 이보다 크면 더 줄여서 보냅니다.
SCREEN_IMAGE_MAX_BYTES = 6 * 1024 * 1024
# 화면 요소의 이름에 싣는 최대 글자 수.
ELEMENT_NAME_MAX_CHARACTERS = 60
# 한 번에 싣는 화면 요소의 최대 수.
ELEMENTS_MAX = 200

_Pixels = Annotated[int, Field(ge=1, le=16384)]


class _Message(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


def pack_image(data: bytes) -> bytes:
    """
    그림을 메시지에 넣을 모양(base64)으로 바꿉니다. 읽는 쪽에서는 바이트로 풀립니다.

    @param data: 그림 파일의 바이트
    """
    return base64.b64encode(data)


class CaptureTarget(StrEnum):
    """무엇을 찍을지."""

    # 지금 쓰는 창과, 그 창이 띄운 메뉴와 대화 상자.
    ACTIVE_WINDOW = "active_window"
    # 지금 쓰는 창이 있는 모니터 전체.
    SCREEN = "screen"


class ElementKind(StrEnum):
    """화면 요소의 종류(VI-02)."""

    BUTTON = "button"
    MENU_ITEM = "menu_item"
    INPUT = "input"
    CHECKBOX = "checkbox"
    RADIO = "radio"
    COMBO_BOX = "combo_box"
    LINK = "link"
    TAB = "tab"
    LIST_ITEM = "list_item"
    TREE_ITEM = "tree_item"
    SLIDER = "slider"
    # 운영체제가 요소로 내놓지 않아 그림에서 읽은 글자 줄입니다(스스로 그린 창: 카카오톡 같은 것).
    TEXT = "text"


class ScreenCaptureArguments(_Message):
    """
    @param target: 무엇을 찍을지
    @param max_long_side: 그림의 긴 변이 이 화소 수를 넘지 않게 줄입니다(모델 프로필이 정한 값).
    @param with_elements: 화면 요소의 목록도 읽을지
    @param max_elements: 읽을 화면 요소의 최대 수
    @param skip_own_windows: 프라이데이가 띄운 창을 빼고 찍을지(PRE-09). 끄면 모니터에 보이는 그대로 찍습니다.
    """

    target: CaptureTarget = CaptureTarget.ACTIVE_WINDOW
    max_long_side: Annotated[int, Field(ge=256, le=4096)] = 1280
    with_elements: bool = False
    max_elements: Annotated[int, Field(ge=1, le=ELEMENTS_MAX)] = 60
    skip_own_windows: bool = True


class ScreenElement(_Message):
    """
    화면 요소 하나. 입력 칸에 적힌 값은 싣지 않습니다(비밀번호 칸 등).

    @param number: 이 캡처 안에서의 번호(1부터). 모델이 이 번호로 대상을 가리킵니다.
    @param kind: 종류
    @param name: 이름(단추의 글, 입력 칸의 꼬리표). 없으면 빈 글
    @param rect: 화면 위의 자리
    @param is_enabled: 누르거나 적을 수 있는지
    """

    number: Annotated[int, Field(ge=1, le=ELEMENTS_MAX)]
    kind: ElementKind
    name: Annotated[str, Field(max_length=ELEMENT_NAME_MAX_CHARACTERS)] = ""
    rect: ScreenRect
    is_enabled: bool = True


class ScreenCaptureData(_Message):
    """
    @param image: PNG 그림
    @param image_width: 그림의 너비(화소)
    @param image_height: 그림의 높이(화소)
    @param rect: 그림이 담은 화면 위의 자리. 그림의 화소를 화면의 자리로 옮길 때 씁니다.
    @param app_name: 찍은 창을 가진 프로그램의 이름. 창이 없으면 None
    @param window_title: 찍은 창의 제목. 창이 없으면 None
    @param elements: 화면 요소(앞에 뜬 메뉴와 대화 상자의 것이 먼저)
    @param elements_cut: 화면 요소가 더 있는데 잘랐는지
    @param without_own_windows: 프라이데이가 띄운 창을 빼고 찍었는지. 빼 달라고 했어도 못 뺐으면 False
    """

    image: Annotated[Base64Bytes, Field(min_length=1, max_length=SCREEN_IMAGE_MAX_BYTES)]
    image_width: _Pixels
    image_height: _Pixels
    rect: ScreenRect
    app_name: str | None = None
    window_title: str | None = None
    elements: Annotated[list[ScreenElement], Field(max_length=ELEMENTS_MAX)] = Field(
        default_factory=list
    )
    elements_cut: bool = False
    without_own_windows: bool = False
