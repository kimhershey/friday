"""
@file host_hotkeys.py
@description 내부 통신 규약(CMN-PROTO-01) — 백엔드가 호스트 에이전트에 전역 단축키를 묻고 바꾸게 하는 메시지입니다(IF-03, UI-19).
@module shared.protocol.host_hotkeys

명령을 주고받는 틀(요청, 결과, 그만두기)은 `shared.protocol.host_control`의 것을 그대로 씁니다.
키의 조합은 `shared.domain.hotkey`의 글("ctrl+alt+m")로 적습니다.
"""

from enum import StrEnum
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field

from shared.domain.hotkey import KEY_COMBO_MAX_CHARACTERS

# 명령 이름.
COMMAND_HOTKEYS_STATUS = "hotkeys.status"
COMMAND_HOTKEYS_SET = "hotkeys.set"


class _Message(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class HotkeyAction(StrEnum):
    """단축키로 시키는 일(UI-19)."""

    # 호출어 대신 눌러서 부릅니다.
    CALL = "call"
    # 음소거를 켜고 끕니다.
    MUTE = "mute"
    # 긴급 정지. 비워 둘 수 없습니다(NF-11).
    STOP = "stop"
    # 최대화 모드와 최소화·음성 모드를 오갑니다.
    SCREEN_MODE = "screen_mode"
    # 판과 기능 창을 잠깐 비켜 두거나 다시 봅니다(UX-01).
    PANELS = "panels"


KeyText = Annotated[str, Field(max_length=KEY_COMBO_MAX_CHARACTERS)]


class HotkeyEntry(_Message):
    """
    일 하나의 단축키.

    @param action: 단축키로 시키는 일
    @param keys: 지금의 키 조합. 단축키를 두지 않았으면 빈 글
    @param is_registered: Windows에 등록돼 눌리면 듣는지. 다른 프로그램이 쓰는 키면 False
    """

    action: HotkeyAction
    keys: KeyText
    is_registered: bool


class HotkeysStatusData(_Message):
    """
    전역 단축키의 지금 상태.

    @param entries: 일마다의 단축키
    """

    entries: tuple[HotkeyEntry, ...]


class HotkeysSetArguments(_Message):
    """
    바꿀 단축키. 적지 않은 일은 그대로 둡니다.

    호스트 에이전트는 잡지 못한 키를 바꾸지 않고 옛 키를 그대로 둡니다. 바뀌었는지는 결과의 `keys`로 압니다.

    @param keys: 일과 그 키 조합. 빈 글이면 그 일의 단축키를 없앱니다(긴급 정지는 없앨 수 없음).
    """

    keys: Annotated[dict[HotkeyAction, KeyText], Field(min_length=1)]
