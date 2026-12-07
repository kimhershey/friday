"""
@file solid_regions.py
@description 표시 창 관리(HST-STAT-04) — 프라이데이 화면에서 입력을 받는 자리를 알아 두고, 마우스가 그 밖에 있으면 클릭을 아래 창으로 넘길지 가리는 계산입니다(UI-15).
@module agent.status.solid_regions

프라이데이 화면은 주 모니터를 덮지만, 입력을 받는 것은 판, 기능 창, 단추가 놓인 자리뿐입니다.
- 화면(웹)이 그 자리들을 사각형의 목록으로 알립니다. 화면의 길이 단위로 오므로 배율을 곱해 실제 화소로 바꿉니다.
- 창을 띄우는 쪽은 마우스의 자리를 살펴 `InputGate.decide`에 묻고, 답이 바뀌면 창의 성질을 바꿉니다.
- 화면이 한 번도 알리지 않았거나 알린 지 오래됐으면(화면이 멈췄거나 다시 열리는 중) 창 전체가 입력을 받습니다.
  화면을 다룰 수 없게 되는 것보다 아래 창을 못 누르는 쪽이 낫습니다.
"""

import math
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass

# 한 번에 받는 사각형의 수. 판, 기능 창, 단추를 모두 더해도 이보다 훨씬 적습니다.
MAX_SOLID_RECTS = 400
# 사각형의 둘레에 더하는 여유(실제 화소). 판의 가장자리를 누를 때 아래 창으로 새지 않게 합니다.
SOLID_MARGIN_PIXELS = 4
# 화면이 알린 자리를 믿는 시간(초). 화면은 바뀐 것이 없어도 이보다 자주 다시 알립니다.
DEFAULT_REPORT_LIFETIME_SECONDS = 5.0

# 받아들이는 배율과 길이의 범위. 벗어나면 잘못된 보고로 보고 버립니다.
_MIN_SCALE = 0.25
_MAX_SCALE = 8.0
_MAX_LENGTH = 100_000.0
_RECT_FIELDS = 4


@dataclass(frozen=True)
class SolidRect:
    """
    입력을 받는 자리 하나. 창의 왼쪽 위를 0으로 하는 실제 화소입니다.

    @param left: 왼쪽 끝
    @param top: 위쪽 끝
    @param right: 오른쪽 끝(이 값은 자리에 들지 않음)
    @param bottom: 아래쪽 끝(이 값은 자리에 들지 않음)
    """

    left: int
    top: int
    right: int
    bottom: int

    def contains(self, x: int, y: int) -> bool:
        """점이 이 자리 안에 있는지 봅니다."""
        return self.left <= x < self.right and self.top <= y < self.bottom


def _read_number(value: object) -> float | None:
    """보고의 값 하나를 수로 읽습니다. 수가 아니거나 범위를 벗어나면 None."""
    # bool은 int의 한 갈래라 따로 거릅니다.
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    number = float(value)
    if not math.isfinite(number) or abs(number) > _MAX_LENGTH:
        return None
    return number


def _read_rect(item: object, scale: float) -> SolidRect | None:
    """화면의 길이 단위로 온 사각형 하나를 실제 화소로 바꿉니다. 모양이 다르거나 넓이가 없으면 None."""
    if not isinstance(item, list | tuple) or len(item) != _RECT_FIELDS:
        return None
    numbers = [_read_number(value) for value in item]
    if any(number is None for number in numbers):
        return None
    left, top, width, height = (number for number in numbers if number is not None)
    if width <= 0 or height <= 0:
        return None
    return SolidRect(
        left=math.floor(left * scale) - SOLID_MARGIN_PIXELS,
        top=math.floor(top * scale) - SOLID_MARGIN_PIXELS,
        right=math.ceil((left + width) * scale) + SOLID_MARGIN_PIXELS,
        bottom=math.ceil((top + height) * scale) + SOLID_MARGIN_PIXELS,
    )


def parse_solid_report(payload: object) -> tuple[SolidRect, ...] | None:
    """
    화면이 알린 입력을 받는 자리를 읽습니다.

    @param payload: `{"scale": 배율, "rects": [[왼쪽, 위, 너비, 높이], ...]}`. 길이는 화면의 길이 단위(CSS 화소)
    @returns: 실제 화소로 바꾼 자리들. 빈 목록이면 입력을 받는 자리가 없다는 뜻. 모양이 다르면 None
    """
    if not isinstance(payload, dict):
        return None
    scale = _read_number(payload.get("scale"))
    rects = payload.get("rects")
    if scale is None or not _MIN_SCALE <= scale <= _MAX_SCALE:
        return None
    if not isinstance(rects, list) or len(rects) > MAX_SOLID_RECTS:
        return None
    parsed = [_read_rect(item, scale) for item in rects]
    # 하나라도 읽지 못했으면 통째로 버립니다. 일부만 믿으면 눌러야 할 자리가 빠질 수 있습니다.
    if any(rect is None for rect in parsed):
        return None
    return tuple(rect for rect in parsed if rect is not None)


class InputGate:
    """창 하나가 지금 입력을 받아야 하는지 가립니다. 화면이 알리는 스레드와 마우스를 살피는 스레드가 함께 씁니다."""

    def __init__(
        self,
        *,
        lifetime_seconds: float = DEFAULT_REPORT_LIFETIME_SECONDS,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        """
        @param lifetime_seconds: 화면이 알린 자리를 믿는 시간(초)
        @param clock: 흐른 시간을 재는 시계
        """
        self._lifetime_seconds = lifetime_seconds
        self._clock = clock
        self._lock = threading.Lock()
        self._rects: tuple[SolidRect, ...] | None = None
        self._reported_at = 0.0
        self._takes_input = True

    def report(self, rects: tuple[SolidRect, ...]) -> None:
        """
        화면이 알린 자리를 받아 둡니다.

        @param rects: 입력을 받는 자리들(실제 화소)
        """
        with self._lock:
            self._rects = rects
            self._reported_at = self._clock()

    def decide(self, x: int, y: int, *, is_button_down: bool) -> bool:
        """
        마우스가 이 자리에 있을 때 창이 입력을 받아야 하는지 정합니다.

        @param x: 창의 왼쪽 끝에서 잰 마우스의 가로 자리(실제 화소)
        @param y: 창의 위쪽 끝에서 잰 마우스의 세로 자리(실제 화소)
        @param is_button_down: 마우스 단추가 눌려 있는지
        @returns: 입력을 받아야 하면 True, 아래 창으로 넘겨야 하면 False
        """
        with self._lock:
            # 1) 화면이 알린 적이 없거나 알린 지 오래됐으면 창 전체가 입력을 받습니다.
            is_fresh = (
                self._rects is not None
                and self._clock() - self._reported_at <= self._lifetime_seconds
            )
            if not is_fresh or self._rects is None:
                self._takes_input = True
                return True

            # 2) 단추를 누른 채 움직이는 동안에는 바꾸지 않습니다. 기능 창을 끌거나 글을 긁다가 놓치지 않고,
            #    아래 창에서 끌던 것이 판 위를 지나도 가로채지 않습니다.
            if is_button_down:
                return self._takes_input

            # 3) 마우스가 알려 온 자리 가운데 하나에 들어 있으면 입력을 받습니다.
            self._takes_input = any(rect.contains(x, y) for rect in self._rects)
            return self._takes_input


@dataclass
class _GatedWindow:
    """입력을 가리는 창 하나의 지금 상태."""

    gate: InputGate
    left: int = 0
    top: int = 0
    is_visible: bool = False
    # 창에 마지막으로 맞춰 둔 값. 창은 입력을 받는 채로 만들어집니다.
    takes_input: bool = True


class GateBoard:
    """
    판 밖의 클릭을 넘기는 창들을 모아 두고, 마우스를 한 번 살필 때마다 성질을 바꿔야 할 창만 알려 줍니다.

    창을 맞추는 스레드(더하기, 옮기기, 띄우기, 빼기)와 마우스를 살피는 스레드(`sweep`)가 함께 씁니다.
    """

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._windows: dict[str, _GatedWindow] = {}

    def add(self, key: str, gate: InputGate) -> None:
        """
        입력을 가릴 창을 더합니다.

        @param key: 창의 이름
        @param gate: 그 창의 입력 가림
        """
        with self._lock:
            self._windows[key] = _GatedWindow(gate=gate)

    def remove(self, key: str) -> None:
        """창을 뺍니다. 모르는 창이면 아무 일도 하지 않습니다."""
        with self._lock:
            self._windows.pop(key, None)

    def set_place(self, key: str, left: int, top: int) -> None:
        """창의 왼쪽 위 자리(실제 화소)를 적어 둡니다. 모르는 창이면 아무 일도 하지 않습니다."""
        with self._lock:
            window = self._windows.get(key)
            if window is not None:
                window.left = left
                window.top = top

    def set_visible(self, key: str, is_visible: bool) -> None:
        """창이 떠 있는지를 적어 둡니다. 모르는 창이면 아무 일도 하지 않습니다."""
        with self._lock:
            window = self._windows.get(key)
            if window is not None:
                window.is_visible = is_visible

    def sweep(
        self, cursor_x: int, cursor_y: int, *, is_button_down: bool
    ) -> list[tuple[str, bool]]:
        """
        마우스의 자리로 창마다 입력을 받을지 정해, 앞서와 달라진 창만 알려 줍니다.

        @param cursor_x: 마우스의 가로 자리(화면 전체에서 잰 실제 화소)
        @param cursor_y: 마우스의 세로 자리(화면 전체에서 잰 실제 화소)
        @param is_button_down: 마우스 단추가 눌려 있는지
        @returns: (창의 이름, 입력을 받아야 하는지)의 목록. 달라진 창이 없으면 빈 목록
        """
        changes: list[tuple[str, bool]] = []
        with self._lock:
            for key, window in self._windows.items():
                # 감춰 둔 창은 건드리지 않습니다.
                if not window.is_visible:
                    continue
                takes_input = window.gate.decide(
                    cursor_x - window.left, cursor_y - window.top, is_button_down=is_button_down
                )
                if takes_input != window.takes_input:
                    window.takes_input = takes_input
                    changes.append((key, takes_input))
        return changes
