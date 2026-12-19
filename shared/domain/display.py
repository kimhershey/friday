"""
@file display.py
@description 화면 표시의 낱말 — 프라이데이 화면의 두 가지 모드(UI-13), 보조 모니터에 띄울 것(UI-11), 마크를 띄울 모니터(UI-12), 주 화면 위에 여는 기능 창(UI-17)입니다.
@module shared.domain.display
"""

from enum import StrEnum


class ScreenMode(StrEnum):
    """프라이데이 화면의 모드."""

    # 최소화·음성 모드: 호출된 동안에만 검은 막과 가운데 마크를 띄웁니다.
    MINIMIZED = "minimized"
    # 최대화 모드: 주 화면(판과 기능 창)을 띄웁니다.
    MAXIMIZED = "maximized"


class SecondaryView(StrEnum):
    """보조 모니터에 띄울 것(UI-11, UI-12). 최대화 모드에서 주 모니터 다음의 모니터에 띄웁니다."""

    # 작업과 활동 기록의 판, 그리고 조작 중인 창의 표시.
    PANELS = "panels"
    # 조작 중인 창의 표시만.
    MARK_ONLY = "mark_only"
    # 띄우지 않습니다.
    NONE = "none"


# 고른 적이 없을 때 보조 모니터에 띄울 것(시안 WSettings의 처음 값).
DEFAULT_SECONDARY_VIEW = SecondaryView.PANELS


class VisualContentAction(StrEnum):
    """
    말로 주고받다가 눈으로 봐야 할 내용(코드, 표, 주소, 긴 목록, 읽지 않은 값)이 생겼을 때 할 일(UI-12).

    최소화·음성 모드에서만 뜻이 있습니다. 어느 쪽이든 화면에 적어 두었다고 말로 알립니다(VR-05).
    """

    # 최대화 모드로 바꿔 보여 줍니다.
    MAXIMIZE = "maximize"
    # 모드는 그대로 두고 말로만 알립니다.
    ANNOUNCE = "announce"


# 고른 적이 없을 때의 값(시안 WSettings의 처음 값).
DEFAULT_VISUAL_CONTENT_ACTION = VisualContentAction.MAXIMIZE


class MarkMonitor(StrEnum):
    """
    마크와 프라이데이 화면을 띄울 모니터(UI-12). 보조 모니터의 화면은 그 다음 모니터에 띄웁니다.

    고른 모니터가 없으면(모니터가 그만큼 없으면) 주 모니터에 띄웁니다.
    낱말의 순서가 모니터의 순서입니다(주 모니터가 맨 앞, 나머지는 Windows가 알려 주는 순서).
    """

    # Windows의 주 모니터.
    PRIMARY = "primary"
    # 주 모니터 다음의 모니터(모니터 2).
    SECOND = "second"
    # 모니터 3과 모니터 4(UX-03). 모니터가 넷을 넘으면 그 뒤의 것은 고를 수 없습니다.
    THIRD = "third"
    FOURTH = "fourth"


def mark_monitor_index(monitor: MarkMonitor) -> int:
    """
    마크를 띄울 모니터의 낱말을 모니터의 순서로 바꿉니다.

    @param monitor: 마크를 띄울 모니터
    @returns: 주 모니터가 0인 순서
    """
    return list(MarkMonitor).index(monitor)


class FeatureWindow(StrEnum):
    """
    주 화면 위에 여는 기능 창(UI-17). 열 수 있는 창이 생길 때 더합니다.

    값은 웹의 창 이름(features/hud/types/windows.ts)과 짝을 이룹니다.
    """

    MODELS = "models"
    MEMORY = "memory"
    APPROVALS = "approvals"
    JOBS = "jobs"
    ACTIVITY = "activity"
    TOOLS = "tools"
    SCHEDULES = "schedules"
    TRAINING_DATA = "training_data"
    SETTINGS = "settings"


# 메뉴 창의 이름. 기능 창은 아니지만 떠 있는 창이라 자리를 기억합니다.
MENU_WINDOW_NAME = "menu"

# 주 화면 위에 떠서 끌어 옮길 수 있는 창의 이름: 메뉴와 기능 창들(UI-17).
FLOATING_WINDOW_NAMES: frozenset[str] = frozenset(
    {MENU_WINDOW_NAME, *(window.value for window in FeatureWindow)}
)

# 판마다 따로 띄우는 작은 창의 이름(UX-01~03). 웹의 판 이름(common/lib/screenView.ts)과 짝을 이룹니다.
# - system, recent, chat: 시스템 판, 최근 수행 판, 대화 판
# - dock: 메뉴와 최소화 단추
# - notices: 알림 판과 승인 판
# - float: 메뉴와 기능 창(한 번에 하나)
# - setup: 첫 설정 화면
PANEL_WINDOW_IDS: tuple[str, ...] = (
    "system",
    "recent",
    "chat",
    "dock",
    "notices",
    "float",
    "setup",
)

# 보조 모니터에 저마다 작은 창으로 띄우는 판의 이름(UI-11, UX-02): 작업 판과 활동 기록 판.
# 판마다 창을 따로 띄울 때, 보조 모니터에 판을 띄우기로 골랐으면 주 모니터의 판처럼 끌어 옮길 수 있게 따로 띄웁니다.
# 웹의 판 이름(common/lib/screenView.ts)과 짝을 이룹니다.
SIDE_PANEL_WINDOW_IDS: tuple[str, ...] = ("side_jobs", "side_activity")

# 자리를 기억하는 창의 이름: 메뉴와 기능 창들, 그리고 판들. float 창은 그 안에 보이는 메뉴나 기능 창의 이름으로 기억합니다.
PLACED_WINDOW_NAMES: frozenset[str] = (
    FLOATING_WINDOW_NAMES
    | (frozenset(PANEL_WINDOW_IDS) - {"float"})
    | frozenset(SIDE_PANEL_WINDOW_IDS)
)

# 접은 상태와 크기를 기억하는 창의 이름(UX-02): 메뉴와 기능 창들, 그리고 제목 줄이 있는 판들
# (주 모니터의 판 셋과 보조 모니터의 판 둘).
# 단추 줄(dock), 알림 판(notices), 첫 설정 화면(setup)은 내용만큼만 차지합니다.
SHAPED_WINDOW_NAMES: frozenset[str] = (
    FLOATING_WINDOW_NAMES
    | frozenset({"system", "recent", "chat"})
    | frozenset(SIDE_PANEL_WINDOW_IDS)
)

# 창의 크기로 받는 값의 한도(CSS 화소). 모니터보다 큰 값은 띄울 때 화면이 안으로 맞춥니다.
WINDOW_SIZE_MIN = 120
WINDOW_SIZE_MAX = 8_000

# 창의 자리로 받는 값의 한도. 화면 밖의 값은 띄울 때 안으로 맞춥니다.
# 판마다 창을 따로 띄울 때의 자리는 모든 모니터를 잇는 좌표(실제 화소)라, 주 모니터의 왼쪽이나 위에 있는
# 모니터에서는 음수입니다.
WINDOW_POSITION_MAX = 20_000
WINDOW_POSITION_MIN = -WINDOW_POSITION_MAX
