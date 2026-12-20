"""
@file ports.py
@description 상태 표시와 긴급 정지(HST-STAT)가 운영체제에 바라는 약속 — 트레이 아이콘, 전역 단축키, 표시 창입니다.
@module agent.status.ports

트레이와 단축키는 운영체제의 스레드에서 돕니다. 사용자가 고른 일은 `submit`으로 넘기고,
받는 쪽(상태 패널)이 이벤트 루프로 옮겨 처리합니다.
"""

from collections.abc import Callable, Sequence
from dataclasses import dataclass
from enum import StrEnum
from typing import Protocol

from shared.domain.display import ScreenMode
from shared.domain.voice import VoiceState
from shared.protocol.host_control import ScreenRect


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
    # 판과 기능 창을 잠깐 비켜 두거나 다시 봅니다(UX-01). 마크는 그대로 둡니다.
    TOGGLE_PANELS = "toggle_panels"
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


class WindowKind(StrEnum):
    """프라이데이가 띄우는 창의 종류(HST-STAT-04)."""

    # 프라이데이 화면(EU-13): 판과 기능 창이 있고 입력을 받습니다. 최대화 모드에서 주 모니터에 띄웁니다.
    SCREEN = "screen"
    # 상태 표시 화면(EU-15): 막과 가운데 마크. 입력을 받지 않습니다. 주 모니터에 띄웁니다.
    OVERLAY = "overlay"
    # 상태 표시 화면에서 마크를 뺀 막. 주 모니터가 아닌 모니터를 덮습니다(UI-11).
    VEIL = "veil"
    # 보조 모니터의 화면: 고른 판과 조작 중인 창의 표시. 판에서만 입력을 받습니다. 최대화 모드에서 띄웁니다(UI-11).
    SIDE = "side"
    # 보조 모니터의 조작 표시: 조작 중인 창의 표시만 그립니다. 입력을 받지 않습니다. 판마다 창을 따로 띄울 때
    # 보조 모니터의 화면 대신 띄웁니다(보조 모니터의 판은 판의 창으로 따로 띄움).
    SIDE_MARK = "side_mark"
    # 판의 창: 판이나 기능 창 하나를 그리는 작은 창. 내용의 크기를 따르고 끌어 옮깁니다(UX-01~03).
    PANEL = "panel"


@dataclass(frozen=True)
class DisplayWindow:
    """
    떠 있어야 할 창 하나.

    @param key: 창을 가리키는 이름. 같은 이름의 창은 다시 만들지 않고 옮기거나 감춥니다.
    @param kind: 창의 종류
    @param rect: 창의 자리와 크기(실제 화소). 모니터 하나를 덮습니다. 판의 창에서는 처음 자리를 재는 모니터입니다.
    @param is_visible: 지금 보여야 하는지. 감춘 창도 만들어 두어 띄울 때 바로 보이게 합니다.
    """

    key: str
    kind: WindowKind
    rect: ScreenRect
    is_visible: bool


class DisplayWindows(Protocol):
    """프라이데이의 창을 만들고 띄우고 감추는 쪽(HST-STAT-04)."""

    def start(self) -> None:
        """창을 띄울 준비를 합니다."""
        ...

    def show(self, windows: Sequence[DisplayWindow]) -> None:
        """
        떠 있어야 할 창의 목록에 맞춥니다. 목록에 없는 창은 닫습니다.

        @param windows: 떠 있어야 할 창 모두
        """
        ...

    def set_capture_excluded(self, is_excluded: bool) -> None:
        """
        막과 마크의 창을 화면 캡처에서 뺄지를 바꿉니다. 다음에 목록을 맞출 때 이미 만든 창에도 입힙니다(UI-12).

        @param is_excluded: 빼면 True
        """
        ...

    def set_panels_on_top(self, is_on_top: bool) -> None:
        """
        판의 창을 늘 다른 창 위에 둘지를 바꿉니다. 다음에 목록을 맞출 때 이미 만든 창에도 입힙니다(UX-01).

        @param is_on_top: 늘 위에 두면 True
        """
        ...

    def close(self) -> None:
        """창을 모두 닫습니다."""
        ...


class MonitorReader(Protocol):
    """모니터의 구성을 읽는 쪽(HST-STAT-05)."""

    def monitors(self) -> list[ScreenRect]:
        """모니터마다 화면 전체의 자리를 내줍니다. 주 모니터가 먼저입니다."""
        ...


class FullscreenProbe(Protocol):
    """화면을 독점하는 프로그램이 앞에 있는지 보는 쪽(HST-STAT-06)."""

    def is_busy(self) -> bool:
        """게임이나 발표처럼 화면 전체를 쓰는 프로그램이 앞에 있으면 True."""
        ...
