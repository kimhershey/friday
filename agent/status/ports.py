"""
@file ports.py
@description 상태 표시와 긴급 정지(HST-STAT)가 운영체제에 바라는 약속 — 트레이 아이콘과 전역 단축키입니다.
@module agent.status.ports

트레이와 단축키는 운영체제의 스레드에서 돕니다. 사용자가 고른 일은 `submit`으로 넘기고,
받는 쪽(상태 패널)이 이벤트 루프로 옮겨 처리합니다.
"""

from collections.abc import Callable
from dataclasses import dataclass
from enum import StrEnum
from typing import Protocol

from shared.domain.display import ScreenMode
from shared.domain.voice import VoiceState


class HostCommand(StrEnum):
    """트레이의 메뉴나 단축키로 시키는 일(UI-14, UI-19)."""

    # 호출어 대신 눌러서 부릅니다.
    CALL = "call"
    # 음소거를 켜거나 끕니다(VO-08).
    TOGGLE_MUTE = "toggle_mute"
    # 긴급 정지(NF-11).
    EMERGENCY_STOP = "emergency_stop"
    # 최대화 모드와 최소화·음성 모드를 오갑니다.
    TOGGLE_SCREEN_MODE = "toggle_screen_mode"
    # 최대화 모드로 엽니다(트레이의 "최대화 모드 열기").
    OPEN_SCREEN = "open_screen"
    # 프라이데이를 모두 끝냅니다(트레이의 "종료").
    QUIT = "quit"


# 사용자가 고른 일을 넘기는 함수. 어느 스레드에서 불러도 됩니다.
type Submit = Callable[[HostCommand], None]


@dataclass(frozen=True)
class TrayView:
    """
    트레이 아이콘이 보일 것.

    @param state: 프라이데이의 상태. 아이콘의 모양과 색, 메뉴의 상태 줄에 씁니다.
    @param is_muted: 음소거인지. 메뉴의 음소거 줄에 표시합니다.
    @param mode: 지금의 화면 모드
    """

    state: VoiceState
    is_muted: bool
    mode: ScreenMode


class TrayIcon(Protocol):
    """시스템 트레이의 아이콘 하나."""

    def start(self, submit: Submit) -> None:
        """아이콘을 띄웁니다. 메뉴에서 고른 일은 `submit`으로 넘깁니다."""
        ...

    def show(self, view: TrayView) -> None:
        """아이콘과 메뉴를 그 상태로 바꿉니다."""
        ...

    def close(self) -> None:
        """아이콘을 지웁니다."""
        ...


class HotkeyRegistrar(Protocol):
    """화면이 떠 있지 않아도 듣는 전역 단축키."""

    def start(self, submit: Submit) -> None:
        """단축키를 듣기 시작합니다. 누른 일은 `submit`으로 넘깁니다."""
        ...

    def register(self, command: HostCommand, keys: str) -> bool:
        """
        그 일의 단축키를 등록합니다. 앞서 등록한 키는 놓습니다.

        @param command: 단축키로 시킬 일
        @param keys: "ctrl+alt+m" 같은 키의 조합
        @returns: 등록했으면 True. 다른 프로그램이 쓰는 키라 등록하지 못했으면 False
        """
        ...

    def unregister(self, command: HostCommand) -> None:
        """
        그 일의 단축키를 놓습니다. 등록한 적이 없으면 아무 일도 없습니다.

        @param command: 단축키를 없앨 일
        """
        ...

    def close(self) -> None:
        """등록한 단축키를 모두 놓습니다."""
        ...
