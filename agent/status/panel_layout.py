"""
@file panel_layout.py
@description 표시 창 관리(HST-STAT-04) — 판마다 따로 띄운 작은 창의 자리와 크기를 정하는 계산입니다(UX-01~03).
@module agent.status.panel_layout

판과 기능 창은 저마다 작은 창 하나에 그립니다. 창 안의 화면(웹)이 내용의 크기, 처음 자리, 기억해 둔 자리를
알리면, 여기서 창의 자리와 크기(실제 화소)를 정합니다. 창을 만들고 옮기는 일은 창을 그리는 도구가 합니다.
- 내용이 없다고 알린 창(너비나 높이가 0)은 띄우지 않습니다.
- 옮긴 적이 없는 창은 처음 자리에 둡니다. 같은 쌓음에 든 창은 위에서 아래로 차례로 놓아 서로 가리지 않습니다.
  처음 자리는 창마다 정한 모니터(보조 모니터의 판은 보조 모니터)에서 잽니다.
- 옮긴 창은 기억해 둔 자리에 둡니다. 그 자리의 모니터가 없어졌으면 처음 자리로 돌아옵니다.
  옮긴 창도 쌓음의 제 칸은 그대로 차지합니다. 한 창을 옮겨도 나머지 창이 빈 칸으로 올라가 옮긴 창 밑으로
  들어가거나 자리가 튀지 않습니다.
- 화면의 길이는 CSS 화소로 오고, 창이 놓일 모니터의 배율을 곱해 실제 화소로 바꿉니다.
"""

import math
import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from enum import StrEnum

from shared.protocol.host_control import ScreenRect

# 창 하나가 알릴 수 있는 길이의 한도(CSS 화소)와 자리의 한도(실제 화소).
MAX_PANEL_LENGTH = 10_000
MAX_PLACE = 100_000
# 한 번에 받는 끌 수 있는 자리와 그 안의 구멍의 수.
MAX_DRAG_RECTS = 40
# 같은 쌓음에 든 창 사이의 틈(CSS 화소). 한 화면에 그리던 때의 판 사이 틈과 같습니다.
STACK_GAP = 14
# 소수 계산의 오차로 한 화소가 더해지지 않게 올림 전에 빼는 값.
_ROUNDING_SLACK = 1e-6
# 옮긴 창이 화면 밖으로 나가도 다시 잡을 수 있게 화면 안에 남기는 길이(CSS 화소).
_KEEP_VISIBLE = 80
_KEEP_TITLE = 40

_NAME_PATTERN = re.compile(r"^[a-z][a-z0-9_]{0,39}$")
_RECT_FIELDS = 4


class HomeAlign(StrEnum):
    """창의 처음 자리를 모니터의 어느 쪽에서 재는지."""

    LEFT = "left"
    RIGHT = "right"
    CENTER = "center"


@dataclass(frozen=True)
class PanelHome:
    """
    옮긴 적이 없는 창의 처음 자리. 길이는 CSS 화소입니다.

    @param align: 가로 자리를 모니터의 어느 쪽에서 재는지. 가운데면 가로세로 모두 모니터의 가운데에 둡니다.
    @param x: 그 쪽 끝에서 떨어진 거리
    @param y: 모니터의 위에서 떨어진 거리
    @param stack: 쌓음의 이름. 같은 이름의 창은 위에서 아래로 차례로 놓습니다. 없으면 혼자 놓습니다.
    @param order: 쌓음 안에서의 차례. 작을수록 위입니다.
    """

    align: HomeAlign
    x: int = 0
    y: int = 0
    stack: str | None = None
    order: int = 0


@dataclass(frozen=True)
class PanelFrame:
    """
    창 안의 화면이 알린 것.

    @param name: 자리를 기억하는 이름. 창 하나가 여러 내용을 바꿔 보이면(메뉴, 기능 창) 내용마다 다릅니다.
    @param width: 내용의 너비(CSS 화소). 0이면 띄우지 않습니다.
    @param height: 내용의 높이(CSS 화소). 0이면 띄우지 않습니다.
    @param home: 처음 자리
    @param place: 기억해 둔 자리(실제 화소, 모든 모니터를 잇는 좌표). 옮긴 적이 없으면 None
    @param takes_focus: 뜰 때 포커스를 받을지. 사용자가 연 창(메뉴, 기능 창)만 받습니다.
    """

    name: str
    width: int
    height: int
    home: PanelHome
    place: tuple[int, int] | None = None
    takes_focus: bool = False

    @property
    def is_empty(self) -> bool:
        """보일 내용이 없는지."""
        return self.width <= 0 or self.height <= 0


@dataclass(frozen=True)
class MonitorArea:
    """
    모니터 하나에서 창을 놓을 수 있는 자리와 배율.

    @param rect: 작업 표시줄을 뺀 자리(실제 화소)
    @param scale: CSS 화소 하나가 실제 화소 몇 개인지
    """

    rect: ScreenRect
    scale: float

    def contains(self, x: int, y: int) -> bool:
        """점이 이 모니터 안에 있는지 봅니다."""
        rect = self.rect
        return rect.left <= x < rect.left + rect.width and rect.top <= y < rect.top + rect.height


@dataclass(frozen=True)
class PanelSpot:
    """
    창 하나를 놓을 곳.

    @param rect: 자리와 크기(실제 화소)
    @param scale: 그 크기를 정한 배율. 창 안의 화면도 이 배율로 그립니다.
    """

    rect: ScreenRect
    scale: float


@dataclass(frozen=True)
class DragRegions:
    """
    창을 끌어 옮길 수 있는 자리(제목 줄)와 그 안의 구멍(단추). 창의 왼쪽 위를 0으로 하는 CSS 화소입니다.

    @param handles: 누르고 끌면 창이 옮겨지는 자리(왼쪽, 위, 너비, 높이)
    @param holes: 그 안에서 끌기로 보지 않는 자리(단추)
    """

    handles: tuple[tuple[float, float, float, float], ...] = ()
    holes: tuple[tuple[float, float, float, float], ...] = ()

    def hits(self, x: float, y: float) -> bool:
        """
        이 자리를 누르면 창을 끄는 것인지 봅니다.

        @param x: 창 안의 가로 자리(CSS 화소)
        @param y: 창 안의 세로 자리(CSS 화소)
        @returns: 끌 수 있는 자리이고 구멍이 아니면 True
        """
        if any(_contains(hole, x, y) for hole in self.holes):
            return False
        return any(_contains(handle, x, y) for handle in self.handles)


def _contains(rect: tuple[float, float, float, float], x: float, y: float) -> bool:
    left, top, width, height = rect
    return left <= x < left + width and top <= y < top + height


def _read_int(value: object, *, low: int, high: int) -> int | None:
    """보고의 값 하나를 정수로 읽습니다. 수가 아니거나 범위를 벗어나면 None."""
    # bool은 int의 한 갈래라 따로 거릅니다.
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    number = float(value)
    if not math.isfinite(number):
        return None
    rounded = round(number)
    if rounded < low or rounded > high:
        return None
    return rounded


def _read_name(value: object) -> str | None:
    if not isinstance(value, str) or _NAME_PATTERN.match(value) is None:
        return None
    return value


def _read_home(value: object) -> PanelHome | None:
    if not isinstance(value, dict):
        return None
    align_value = value.get("align")
    if not isinstance(align_value, str):
        return None
    try:
        align = HomeAlign(align_value)
    except ValueError:
        return None
    x = _read_int(value.get("x", 0), low=0, high=MAX_PANEL_LENGTH)
    y = _read_int(value.get("y", 0), low=0, high=MAX_PANEL_LENGTH)
    order = _read_int(value.get("order", 0), low=0, high=100)
    stack_value = value.get("stack")
    stack = None if stack_value is None else _read_name(stack_value)
    if x is None or y is None or order is None or (stack_value is not None and stack is None):
        return None
    return PanelHome(align=align, x=x, y=y, stack=stack, order=order)


def _read_place(value: object) -> tuple[int, int] | None:
    if not isinstance(value, dict):
        return None
    x = _read_int(value.get("x"), low=-MAX_PLACE, high=MAX_PLACE)
    y = _read_int(value.get("y"), low=-MAX_PLACE, high=MAX_PLACE)
    if x is None or y is None:
        return None
    return (x, y)


def parse_panel_frame(payload: object) -> PanelFrame | None:
    """
    창 안의 화면이 알린 크기와 자리를 읽습니다.

    @param payload: `{"name", "width", "height", "home": {"align", "x", "y", "stack", "order"},
        "place": {"x", "y"} | null, "focus": bool}`
    @returns: 읽은 값. 모양이 다르면 None(앞서 받은 값을 그대로 씀)
    """
    if not isinstance(payload, dict):
        return None
    name = _read_name(payload.get("name"))
    width = _read_int(payload.get("width"), low=0, high=MAX_PANEL_LENGTH)
    height = _read_int(payload.get("height"), low=0, high=MAX_PANEL_LENGTH)
    home = _read_home(payload.get("home"))
    if name is None or width is None or height is None or home is None:
        return None
    place_value = payload.get("place")
    place = None if place_value is None else _read_place(place_value)
    if place_value is not None and place is None:
        return None
    return PanelFrame(
        name=name,
        width=width,
        height=height,
        home=home,
        place=place,
        takes_focus=payload.get("focus") is True,
    )


def _read_rects(value: object) -> tuple[tuple[float, float, float, float], ...] | None:
    if not isinstance(value, list) or len(value) > MAX_DRAG_RECTS:
        return None
    rects: list[tuple[float, float, float, float]] = []
    for item in value:
        if not isinstance(item, list | tuple) or len(item) != _RECT_FIELDS:
            return None
        numbers = [
            _read_int(number, low=-MAX_PANEL_LENGTH, high=MAX_PANEL_LENGTH) for number in item
        ]
        if any(number is None for number in numbers):
            return None
        left, top, width, height = (float(number) for number in numbers if number is not None)
        if width > 0 and height > 0:
            rects.append((left, top, width, height))
    return tuple(rects)


def parse_drag_regions(payload: object) -> DragRegions | None:
    """
    창 안의 화면이 알린 끌 수 있는 자리를 읽습니다.

    @param payload: `{"handles": [[왼쪽, 위, 너비, 높이], ...], "holes": [...]}`
    @returns: 읽은 값. 모양이 다르면 None
    """
    if not isinstance(payload, dict):
        return None
    handles = _read_rects(payload.get("handles", []))
    holes = _read_rects(payload.get("holes", []))
    if handles is None or holes is None:
        return None
    return DragRegions(handles=handles, holes=holes)


def _scaled(length: int, scale: float) -> int:
    """
    CSS 화소의 길이를 실제 화소로 바꿉니다. 0이 되지 않게 합니다.

    반 화소로 떨어지면 올립니다(배율 150퍼센트에서 홀수 길이). 내리면 창이 내용보다 작아져 아래나 오른쪽
    끝의 테두리가 잘립니다.
    """
    return max(1, math.ceil(length * scale - _ROUNDING_SLACK))


def panel_size(frame: PanelFrame, scale: float) -> tuple[int, int]:
    """
    창의 크기를 실제 화소로 셈합니다.

    @param frame: 화면이 알린 내용의 크기
    @param scale: 창이 놓인 모니터의 배율
    @returns: 너비와 높이(실제 화소)
    """
    return _scaled(frame.width, scale), _scaled(frame.height, scale)


def _home_left(frame: PanelFrame, area: MonitorArea, width: int) -> int:
    rect = area.rect
    if frame.home.align is HomeAlign.CENTER:
        return rect.left + (rect.width - width) // 2
    offset = round(frame.home.x * area.scale)
    if frame.home.align is HomeAlign.RIGHT:
        return rect.left + rect.width - offset - width
    return rect.left + offset


def _clamp_into(left: int, top: int, width: int, area: MonitorArea) -> tuple[int, int]:
    """창의 제목 줄이 모니터 안에 남도록 자리를 맞춥니다."""
    rect = area.rect
    keep = round(_KEEP_VISIBLE * area.scale)
    keep_title = round(_KEEP_TITLE * area.scale)
    lowest_left = rect.left + keep - width
    highest_left = rect.left + rect.width - keep
    highest_top = rect.top + rect.height - keep_title
    return (
        min(max(left, lowest_left), max(lowest_left, highest_left)),
        min(max(top, rect.top), max(rect.top, highest_top)),
    )


def _fit_home(left: int, top: int, width: int, height: int, area: MonitorArea) -> tuple[int, int]:
    """처음 자리의 창이 모니터 아래나 오른쪽으로 넘치면 안으로 끌어 올립니다."""
    rect = area.rect
    fitted_left = max(rect.left, min(left, rect.left + rect.width - width))
    fitted_top = max(rect.top, min(top, rect.top + rect.height - height))
    return fitted_left, fitted_top


def _area_of_place(
    frame: PanelFrame,
    area_at: Callable[[int, int], MonitorArea | None],
    near_at: Callable[[int, int], MonitorArea | None] | None,
) -> MonitorArea | None:
    """
    옮긴 창이 놓일 모니터를 찾습니다.

    왼쪽 위 귀퉁이가 모니터 안이면 그 모니터입니다. 귀퉁이만 화면 밖으로 나갔고 창이 가장 가까운 모니터에
    걸쳐 있으면 그 모니터로 봅니다(창을 화면 왼쪽이나 위로 조금 넘겨 놓았을 때 처음 자리로 튀지 않게).
    어느 모니터에도 걸치지 않으면(그 모니터를 뽑았을 때) None입니다.
    """
    if frame.place is None:
        return None
    x, y = frame.place
    area = area_at(x, y)
    if area is not None or near_at is None:
        return area
    near = near_at(x, y)
    if near is None:
        return None
    rect = near.rect
    width = _scaled(frame.width, near.scale)
    height = _scaled(frame.height, near.scale)
    is_across = x < rect.left + rect.width and x + width > rect.left
    is_down = y < rect.top + rect.height and y + height > rect.top
    return near if is_across and is_down else None


def place_panels(
    frames: Mapping[str, PanelFrame],
    home: MonitorArea,
    area_at: Callable[[int, int], MonitorArea | None],
    near_at: Callable[[int, int], MonitorArea | None] | None = None,
    *,
    homes: Mapping[str, MonitorArea] | None = None,
) -> dict[str, PanelSpot]:
    """
    창마다 놓을 자리와 크기를 정합니다.

    @param frames: 창의 이름(key)마다 화면이 알린 것
    @param home: 처음 자리를 재는 모니터(마크를 띄우는 모니터)
    @param area_at: 기억해 둔 자리가 놓인 모니터를 찾는 함수. 그 자리에 모니터가 없으면 None
    @param near_at: 그 자리에서 가장 가까운 모니터를 찾는 함수. 창의 왼쪽 위 귀퉁이만 화면 밖으로 나간
        창(왼쪽이나 위로 조금 넘긴 창)을 그 모니터의 창으로 보는 데 씁니다. 없으면 그런 창은 처음 자리로 갑니다.
    @param homes: 창의 이름마다 처음 자리를 재는 모니터. 여기에 없는 창은 `home`에서 잽니다.
    @returns: 띄울 창의 자리와 크기(실제 화소), 그 크기를 정한 배율. 내용이 없는 창은 들어 있지 않습니다.
    """
    spots: dict[str, PanelSpot] = {}
    homeless: dict[str, PanelFrame] = {}
    home_default = home

    # 1) 옮긴 창: 기억해 둔 자리에, 그 자리 모니터의 배율로 놓습니다. 모니터가 없어졌으면 처음 자리로 돌립니다.
    for key, frame in frames.items():
        if frame.is_empty:
            continue
        area = None if frame.place is None else _area_of_place(frame, area_at, near_at)
        if frame.place is None or area is None:
            homeless[key] = frame
            continue
        width = _scaled(frame.width, area.scale)
        height = _scaled(frame.height, area.scale)
        left, top = _clamp_into(frame.place[0], frame.place[1], width, area)
        spots[key] = PanelSpot(
            rect=ScreenRect(left=left, top=top, width=width, height=height), scale=area.scale
        )

    # 2) 옮기지 않은 창: 창마다 정한 모니터의 처음 자리에 놓습니다. 같은 모니터, 같은 쌓음의 창은 차례대로
    #    아래로 이어 놓습니다. 옮긴 창도 쌓음의 제 칸은 차지해, 남은 창이 그 칸으로 올라가지 않습니다.
    next_top: dict[tuple[ScreenRect, str], int] = {}
    stacked = {
        key: frame
        for key, frame in frames.items()
        if key in homeless or (key in spots and frame.home.stack is not None)
    }
    ordered = sorted(stacked.items(), key=lambda item: (item[1].home.order, item[0]))
    for key, frame in ordered:
        home = _home_of(key, home_default, homes)
        width = _scaled(frame.width, home.scale)
        height = _scaled(frame.height, home.scale)
        left = _home_left(frame, home, width)
        if frame.home.align is HomeAlign.CENTER:
            top = home.rect.top + (home.rect.height - height) // 2
        else:
            top = home.rect.top + round(frame.home.y * home.scale)
        stack = None if frame.home.stack is None else (home.rect, frame.home.stack)
        if stack is not None:
            top = max(top, next_top.get(stack, top))
        left, top = _fit_home(left, top, width, height, home)
        if stack is not None:
            next_top[stack] = top + height + round(STACK_GAP * home.scale)
        if key not in homeless:
            # 옮긴 창: 제 칸만 차지하고, 자리는 1)에서 정한 대로 둡니다.
            continue
        spots[key] = PanelSpot(
            rect=ScreenRect(left=left, top=top, width=width, height=height), scale=home.scale
        )
    return spots


def _home_of(
    key: str, default: MonitorArea, homes: Mapping[str, MonitorArea] | None
) -> MonitorArea:
    """창의 처음 자리를 재는 모니터를 고릅니다. 따로 정하지 않은 창은 기본 모니터에서 잽니다."""
    if homes is None:
        return default
    return homes.get(key, default)


def layout_panels(
    frames: Mapping[str, PanelFrame],
    home: MonitorArea,
    area_at: Callable[[int, int], MonitorArea | None],
    near_at: Callable[[int, int], MonitorArea | None] | None = None,
    *,
    homes: Mapping[str, MonitorArea] | None = None,
) -> dict[str, ScreenRect]:
    """
    창마다 놓을 자리와 크기만 정합니다. 받는 값은 `place_panels`와 같습니다.

    @returns: 띄울 창의 자리와 크기(실제 화소). 내용이 없는 창은 들어 있지 않습니다.
    """
    spots = place_panels(frames, home, area_at, near_at, homes=homes)
    return {key: spot.rect for key, spot in spots.items()}
