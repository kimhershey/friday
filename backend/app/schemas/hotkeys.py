"""
@file hotkeys.py
@description schema — 설정 창의 단축키 탭(UI-19)이 읽고 바꾸는 전역 단축키의 모양입니다.
@module backend.app.schemas.hotkeys
"""

from enum import StrEnum
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field

from shared.domain.hotkey import KEY_COMBO_MAX_CHARACTERS
from shared.protocol.host_hotkeys import HotkeyAction


class _Schema(BaseModel):
    """모르는 항목을 받지 않는 공통 모양."""

    model_config = ConfigDict(extra="forbid", frozen=True)


class HotkeysAvailability(StrEnum):
    """전역 단축키를 볼 수 있는지."""

    READY = "ready"  # 호스트 에이전트가 알리고 바꿀 수 있음
    HOST_OFFLINE = "host_offline"  # 호스트 에이전트가 붙어 있지 않음
    UNSUPPORTED = (
        "unsupported"  # 호스트 에이전트가 전역 단축키를 쓸 수 없음(Windows가 아니거나 꺼 둠)
    )


class HotkeyView(_Schema):
    """
    일 하나의 단축키.

    @param action: 단축키로 시키는 일
    @param keys: 지금의 키 조합("ctrl+alt+m"). 두지 않았으면 빈 글
    @param is_registered: 눌리면 듣는지. 다른 프로그램이 쓰는 키면 False
    """

    action: HotkeyAction
    keys: str
    is_registered: bool


class HotkeysView(_Schema):
    """
    전역 단축키의 지금 상태.

    @param availability: 단축키를 볼 수 있는지. 볼 수 없으면 목록이 비어 있습니다.
    @param hotkeys: 일마다의 단축키
    """

    availability: HotkeysAvailability
    hotkeys: tuple[HotkeyView, ...] = ()


class HotkeyBody(_Schema):
    """
    바꿀 단축키 하나.

    @param action: 단축키로 시키는 일
    @param keys: 새 키 조합. 빈 글이면 그 일의 단축키를 없앱니다(긴급 정지는 없앨 수 없음).
    """

    action: HotkeyAction
    keys: Annotated[str, Field(max_length=KEY_COMBO_MAX_CHARACTERS)]
