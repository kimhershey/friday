"""
@file display_plan.py
@description 표시 창 관리(HST-STAT-04) — 화면 모드, 호출됐는지, 모니터의 구성으로 떠 있어야 할 창을 정하는 계산입니다.
@module agent.status.display_plan

- 프라이데이 화면은 주 모니터를 덮고, 최대화 모드에서만 보입니다(UI-13).
- 상태 표시 화면은 모니터마다 하나씩이고, 호출된 동안에만 보입니다. 마크는 주 모니터에만 있고
  나머지 모니터에는 막만 덮습니다(UI-10, UI-11). 최대화 모드의 주 모니터는 프라이데이 화면이 막과 마크를 그립니다.
- 보조 모니터의 화면은 주 모니터 다음의 모니터 하나를 덮고, 최대화 모드에서만 보입니다. 보조 모니터에 띄울 것을
  골랐고 모니터가 둘 이상일 때만 둡니다(UI-11).
- 화면을 독점하는 프로그램이 앞에 있으면, 최소화·음성 모드에서는 막과 마크를 띄우지 않습니다.
- 판마다 창을 따로 띄울 때(UX-01~03)는 프라이데이 화면 대신 판의 창들을 둡니다. 판의 창은 최대화 모드에서만
  보이고, 주 모니터의 상태 표시 화면이 최대화 모드 내내 마크를 그립니다(막은 호출된 동안에만 화면이 그림).
- 판마다 창을 따로 띄울 때는 보조 모니터의 판(작업, 활동 기록)도 저마다 판의 창으로 띄웁니다. 그래야 주 모니터의
  판처럼 끌어 옮길 수 있습니다. 보조 모니터를 덮는 창에는 조작 중인 창의 표시만 남기고 입력을 받지 않게 합니다.
- 판을 비켜 둔 동안(UX-01)에는 판의 창과 보조 모니터의 화면을 감추고 마크만 남깁니다. 프라이데이 화면 하나로
  그릴 때는 마크도 그 창이 그리므로 비켜 두지 않습니다.
창은 감췄을 때도 목록에 둡니다. 미리 만들어 두어야 호출됐을 때 바로 보입니다.
"""

from collections.abc import Sequence
from dataclasses import dataclass

from agent.status.display_messages import panel_key
from agent.status.ports import DisplayWindow, WindowKind
from shared.domain.display import (
    PANEL_WINDOW_IDS,
    SIDE_PANEL_WINDOW_IDS,
    MarkMonitor,
    ScreenMode,
    SecondaryView,
    mark_monitor_index,
)
from shared.domain.voice import ListeningState, VoiceState
from shared.protocol.host_control import ScreenRect

SCREEN_WINDOW_KEY = "screen"
SIDE_WINDOW_KEY = "side"
# 보조 모니터의 화면을 띄우는 모니터의 순서. 주 모니터(0) 다음입니다.
_SIDE_MONITOR_INDEX = 1

# 호출 전이라 막과 마크를 띄우지 않는 상태. 화면(웹)이 막을 그리지 않는 상태와 같습니다.
_QUIET_STATES = frozenset({VoiceState.IDLE, VoiceState.MUTED, VoiceState.UNAVAILABLE})


@dataclass(frozen=True)
class DisplayInputs:
    """
    떠 있어야 할 창을 정할 때 보는 것.

    @param mode: 화면 모드
    @param is_called: 호출된 동안인지(듣는 중, 생각하는 중, 말하는 중, 수행 중, 승인 대기)
    @param monitors: 모니터마다의 자리. 주 모니터가 먼저입니다.
    @param is_fullscreen_busy: 화면을 독점하는 프로그램이 앞에 있는지
    @param secondary: 보조 모니터에 띄울 것(UI-11)
    @param uses_panel_windows: 판과 기능 창을 저마다 작은 창으로 띄울지(UX-01~03)
    @param are_panels_hidden: 판과 기능 창을 잠깐 비켜 두었는지(UX-01). 판마다 창을 따로 띄울 때만 따릅니다.
    """

    mode: ScreenMode
    is_called: bool
    monitors: tuple[ScreenRect, ...]
    is_fullscreen_busy: bool = False
    secondary: SecondaryView = SecondaryView.NONE
    uses_panel_windows: bool = False
    are_panels_hidden: bool = False


def is_called(state: VoiceState, listening: ListeningState | None) -> bool:
    """
    막과 마크를 띄울 때인지 판단합니다.

    @param state: 트레이에 보이는 프라이데이의 상태
    @param listening: 호스트 에이전트의 듣기 상태. 음성 대화 없이 돌면 None
    @returns: 호출된 동안이면 True
    """
    # 호출어를 막 들었을 때는 백엔드가 알리기 전이라도 창을 먼저 띄워 둡니다(UI-10).
    if listening is ListeningState.LISTENING:
        return True
    return state not in _QUIET_STATES


def overlay_key(index: int) -> str:
    """
    모니터의 순서로 상태 표시 화면의 이름을 만듭니다.

    @param index: 모니터의 순서. 주 모니터가 0입니다.
    @returns: 창의 이름
    """
    return f"overlay-{index}"


def plan_windows(inputs: DisplayInputs, *, over_fullscreen: bool) -> tuple[DisplayWindow, ...]:
    """
    떠 있어야 할 창을 정합니다.

    @param inputs: 화면 모드, 호출됐는지, 모니터의 구성, 화면을 독점하는 프로그램이 있는지
    @param over_fullscreen: 화면을 독점하는 프로그램 위에도 막과 마크를 띄울지(UI-12)
    @returns: 떠 있어야 할 창 모두. 모니터를 읽지 못했으면 빈 목록
    """
    if not inputs.monitors:
        return ()
    is_maximized = inputs.mode is ScreenMode.MAXIMIZED
    # 최대화 모드는 사용자가 스스로 연 화면이라, 화면을 독점하는 프로그램이 있어도 띄웁니다.
    is_held_back = inputs.is_fullscreen_busy and not over_fullscreen and not is_maximized
    shows_overlays = inputs.is_called and not is_held_back

    # 1) 프라이데이 화면: 주 모니터를 덮고 최대화 모드에서만 보입니다. 판마다 창을 따로 띄울 때는
    #    판의 창들이 그 자리를 대신합니다. 판의 창의 자리는 내용을 듣고 정하므로, 여기서는 모니터만 알립니다.
    primary = inputs.monitors[0]
    # 비켜 둔 동안에는 판의 창과 보조 모니터의 화면을 감추고, 마크(상태 표시 화면)만 남깁니다.
    is_set_aside = inputs.uses_panel_windows and inputs.are_panels_hidden
    shows_panels = is_maximized and not is_set_aside
    if inputs.uses_panel_windows:
        windows = [
            DisplayWindow(
                key=panel_key(panel_id),
                kind=WindowKind.PANEL,
                rect=primary,
                is_visible=shows_panels,
            )
            for panel_id in PANEL_WINDOW_IDS
        ]
    else:
        windows = [
            DisplayWindow(
                key=SCREEN_WINDOW_KEY,
                kind=WindowKind.SCREEN,
                rect=primary,
                is_visible=is_maximized,
            )
        ]

    # 2) 보조 모니터의 화면: 띄울 것을 골랐고 모니터가 더 있으면, 주 모니터 다음의 모니터에 둡니다.
    has_side_monitor = len(inputs.monitors) > _SIDE_MONITOR_INDEX
    if inputs.secondary is not SecondaryView.NONE and has_side_monitor:
        windows.extend(_side_windows(inputs, is_visible=shows_panels))

    # 3) 상태 표시 화면: 모니터마다 하나. 최대화 모드의 주 모니터는 프라이데이 화면이 대신 그립니다.
    #    판마다 창을 따로 띄울 때는 프라이데이 화면이 없으므로, 주 모니터의 상태 표시 화면을 최대화 모드
    #    내내 띄워 마크를 그리게 합니다.
    for index, monitor in enumerate(inputs.monitors):
        is_primary = index == 0
        is_mark_of_maximized = is_primary and is_maximized
        is_visible = inputs.uses_panel_windows if is_mark_of_maximized else shows_overlays
        windows.append(
            DisplayWindow(
                key=overlay_key(index),
                kind=WindowKind.OVERLAY if is_primary else WindowKind.VEIL,
                rect=monitor,
                is_visible=is_visible,
            )
        )
    return tuple(windows)


def _side_windows(inputs: DisplayInputs, *, is_visible: bool) -> list[DisplayWindow]:
    """
    보조 모니터에 둘 창을 정합니다. 보조 모니터가 있고 띄울 것을 골랐을 때만 부릅니다.

    @param inputs: 모니터의 구성, 보조 모니터에 띄울 것, 판마다 창을 따로 띄울지
    @param is_visible: 지금 보여야 하는지(최대화 모드이고 판을 비켜 두지 않았는지)
    @returns: 보조 모니터를 덮는 창 하나와, 판마다 창을 따로 띄울 때의 판의 창들
    """
    side_monitor = inputs.monitors[_SIDE_MONITOR_INDEX]
    # 한 화면에 그릴 때는 보조 모니터를 덮는 창이 판과 조작 중인 창의 표시를 함께 그립니다.
    if not inputs.uses_panel_windows:
        return [
            DisplayWindow(
                key=SIDE_WINDOW_KEY, kind=WindowKind.SIDE, rect=side_monitor, is_visible=is_visible
            )
        ]

    # 판마다 창을 따로 띄울 때: 덮는 창에는 조작 중인 창의 표시만 남기고, 판은 저마다 창으로 띄웁니다.
    # 판의 창의 자리는 내용을 듣고 정하므로, 여기서는 처음 자리를 재는 모니터(보조 모니터)만 알립니다.
    windows = [
        DisplayWindow(
            key=SIDE_WINDOW_KEY, kind=WindowKind.SIDE_MARK, rect=side_monitor, is_visible=is_visible
        )
    ]
    if inputs.secondary is SecondaryView.PANELS:
        windows.extend(
            DisplayWindow(
                key=panel_key(panel_id),
                kind=WindowKind.PANEL,
                rect=side_monitor,
                is_visible=is_visible,
            )
            for panel_id in SIDE_PANEL_WINDOW_IDS
        )
    return windows


def arrange_monitors(
    monitors: Sequence[ScreenRect], mark_monitor: MarkMonitor
) -> tuple[ScreenRect, ...]:
    """
    마크를 띄울 모니터가 맨 앞에 오게 모니터의 순서를 고칩니다(UI-12).

    맨 앞의 모니터에 프라이데이 화면과 마크를, 그 다음 모니터에 보조 모니터의 화면을 띄웁니다.

    @param monitors: 모니터마다의 자리. 주 모니터가 먼저입니다.
    @param mark_monitor: 마크를 띄울 모니터
    @returns: 마크를 띄울 모니터부터 놓은 자리. 고른 모니터가 없으면 그대로
    """
    arranged = tuple(monitors)
    chosen = mark_monitor_index(mark_monitor)
    if chosen == 0 or chosen >= len(arranged):
        return arranged
    # 고른 모니터를 맨 앞으로 옮깁니다. 주 모니터가 그 다음이라 보조 모니터의 화면은 주 모니터에 뜹니다.
    return (arranged[chosen], *arranged[:chosen], *arranged[chosen + 1 :])


def same_monitors(first: Sequence[ScreenRect], second: Sequence[ScreenRect]) -> bool:
    """
    두 모니터 구성이 같은지 견줍니다.

    @param first: 모니터마다의 자리
    @param second: 견줄 모니터마다의 자리
    @returns: 수, 순서, 자리, 크기가 모두 같으면 True
    """
    return list(first) == list(second)
