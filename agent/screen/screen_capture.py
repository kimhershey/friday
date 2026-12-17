"""
@file screen_capture.py
@description 화면(HST-SCR-01, HST-SCR-02) — 지금 쓰는 창이나 모니터를 찍고, 그 안의 화면 요소를 읽어 번호를 붙입니다(VI-01, VI-02).
@module agent.screen.screen_capture

운영체제를 다루는 일은 `ScreenGrabber`와 `ElementReader`에 맡기고, 여기서는 무엇을 찍을지 고르고 그림을 만듭니다.
- "지금 쓰는 창"은 맨 앞에 있는 창 가운데 프라이데이가 띄우지 않은 첫 창입니다.
- 프라이데이의 창을 빼고 찍을 때(PRE-09)는 창을 하나씩 따로 찍어 뒤에서부터 겹칩니다.
  그 창이 띄운 메뉴와 대화 상자는 따로 뜬 창이라 함께 겹칩니다.
- 화면 요소는 앞에 뜬 창의 것부터 번호를 붙이고, 앞의 창에 가린 것은 뺍니다.
"""

import asyncio
import logging
from collections.abc import Sequence
from dataclasses import dataclass

from agent.control.ports import AppController, AppWindow, ControlError, WindowShowState
from agent.control.window_layout import area_index
from agent.screen.image_codec import blank, encode_png, paste, shrink, to_image
from agent.screen.own_windows import OwnWindows
from agent.screen.ports import (
    ElementReader,
    RawElement,
    RawImage,
    ScreenGrabber,
    Surface,
    TextLine,
    TextReader,
)
from agent.screen.rects import center, contains, intersects, union
from shared.protocol.host_control import ControlErrorCode, ScreenRect
from shared.protocol.host_screen import (
    ELEMENT_NAME_MAX_CHARACTERS,
    SCREEN_IMAGE_MAX_BYTES,
    CaptureTarget,
    ElementKind,
    ScreenCaptureArguments,
    ScreenCaptureData,
    ScreenElement,
    pack_image,
)

logger = logging.getLogger(__name__)

# 창이 없는 자리를 채우는 바탕의 밝기.
_BACKGROUND_GRAY = 32
# 그림이 한도를 넘을 때마다 긴 변을 이만큼으로 줄여 다시 묶습니다.
_SHRINK_STEP = 0.75
_MIN_LONG_SIDE = 256
# 번호를 붙일 만큼 고르려고, 달라는 수의 몇 배를 읽습니다(가린 것과 겹친 것을 빼면 줄어듭니다).
_READ_FACTOR = 3
# 이름이 없어도 쓸모가 있는 종류(어디에 적을지 가리킬 수 있어야 함).
_NAMELESS_KINDS = frozenset({ElementKind.INPUT, ElementKind.COMBO_BOX})
# 운영체제에서 읽은 화면 요소가 이보다 적으면 그림에서 글자를 읽어 요소로 덧붙입니다.
# 카카오톡처럼 스스로 그린 창은 요소를 서너 개(그것도 광고)만 내놓아, 모델이 누를 곳을 고를 수 없었습니다.
_FEW_ELEMENTS = 12

_FAILED = "화면을 찍지 못했습니다: {reason}"
_NO_WINDOW = "찍을 창이 없습니다. 창이 하나도 떠 있지 않거나 모두 내려져 있습니다."
_NO_MONITOR = "모니터를 찾지 못했습니다."


@dataclass(frozen=True)
class _Plan:
    """
    무엇을 어디까지 찍을지.

    @param area: 그림이 담을 화면 위의 자리
    @param pieces: 겹쳐 그릴 창(앞에 있는 것부터)
    @param active: 지금 쓰는 창과 그 창이 띄운 창(앞에 있는 것부터). 화면 요소를 읽는 대상입니다.
    @param target: 지금 쓰는 창. 없으면 None
    """

    area: ScreenRect
    pieces: tuple[Surface, ...]
    active: tuple[Surface, ...]
    target: AppWindow | None


def clean_name(name: str) -> str:
    """
    화면 요소의 이름을 다듬습니다.

    @param name: 운영체제에서 읽은 이름
    @returns: 줄바꿈과 겹친 빈칸을 빈칸 하나로 바꾸고 길이를 자른 이름
    """
    return " ".join(name.split())[:ELEMENT_NAME_MAX_CHARACTERS]


def number_elements(
    groups: Sequence[tuple[Surface, Sequence[RawElement]]], area: ScreenRect, limit: int
) -> tuple[list[ScreenElement], bool]:
    """
    읽은 화면 요소 가운데 쓸 것을 골라 번호를 붙입니다.

    @param groups: 창과 그 창에서 읽은 요소(앞에 있는 창부터)
    @param area: 그림이 담은 자리. 가운데가 이 밖에 있는 요소는 뺍니다.
    @param limit: 번호를 붙일 최대 수
    @returns: (번호를 붙인 요소, 더 있는데 잘랐는지)
    """
    chosen: list[ScreenElement] = []
    seen: set[tuple[ElementKind, str, ScreenRect]] = set()
    front_rects: list[ScreenRect] = []

    for surface, elements in groups:
        for element in elements:
            name = clean_name(element.name)
            middle = center(element.rect)

            # 1) 보이지 않거나, 가리킬 수 없거나, 앞의 창에 가린 것을 뺍니다.
            has_size = element.rect.width > 0 and element.rect.height > 0
            is_visible = has_size and not element.is_offscreen and contains(area, middle)
            is_useful = bool(name) or element.kind in _NAMELESS_KINDS
            is_covered = any(contains(rect, middle) for rect in front_rects)
            if not is_visible or not is_useful or is_covered:
                continue

            # 2) 같은 것이 두 번 읽힌 것을 뺍니다.
            key = (element.kind, name, element.rect)
            if key in seen:
                continue
            seen.add(key)

            # 3) 한도를 넘으면 그만 읽고 잘랐다고 알립니다.
            if len(chosen) >= limit:
                return chosen, True
            chosen.append(
                ScreenElement(
                    number=len(chosen) + 1,
                    kind=element.kind,
                    name=name,
                    rect=element.rect,
                    is_enabled=element.is_enabled,
                )
            )
        front_rects.append(surface.rect)
    return chosen, False


def add_text_elements(
    elements: Sequence[ScreenElement], lines: Sequence[TextLine], area: ScreenRect, limit: int
) -> tuple[list[ScreenElement], bool]:
    """
    그림에서 읽은 글자 줄을 '글자' 요소로 덧붙입니다.

    이미 읽은 요소와 같은 자리에 같은 글자가 있으면 넣지 않습니다.

    @param elements: 운영체제에서 읽어 번호를 붙인 요소
    @param lines: 그림에서 읽은 글자 줄(그림 안의 자리)
    @param area: 그림이 담은 화면의 자리
    @param limit: 번호를 붙일 최대 수
    @returns: (덧붙인 요소, 더 있는데 잘랐는지)
    """
    chosen = list(elements)
    for line in lines:
        name = clean_name(line.text)
        rect = ScreenRect(
            left=area.left + line.rect.left,
            top=area.top + line.rect.top,
            width=line.rect.width,
            height=line.rect.height,
        )
        middle = center(rect)
        if not name or not contains(area, middle):
            continue
        if any(_same_words(e.name, name) and contains(e.rect, middle) for e in chosen):
            continue
        if len(chosen) >= limit:
            return chosen, True
        chosen.append(
            ScreenElement(number=len(chosen) + 1, kind=ElementKind.TEXT, name=name, rect=rect)
        )
    return chosen, False


def _same_words(first: str, second: str) -> bool:
    """빈칸을 빼고 보아 한쪽이 다른 쪽에 들어 있는지 봅니다."""
    first, second = "".join(first.split()), "".join(second.split())
    return bool(first) and bool(second) and (first in second or second in first)


class ScreenCapture:
    """화면을 찍으라는 명령을 받아 그림과 화면 요소를 돌려줍니다."""

    def __init__(
        self,
        grabber: ScreenGrabber,
        apps: AppController,
        *,
        own: OwnWindows,
        elements: ElementReader | None = None,
        texts: TextReader | None = None,
        image_max_bytes: int = SCREEN_IMAGE_MAX_BYTES,
    ) -> None:
        """
        @param grabber: 화면을 찍는 구현
        @param apps: 창을 알아보는 구현
        @param own: 프라이데이가 띄운 창을 가려 주는 규칙
        @param elements: 화면 요소를 읽는 구현. 없으면 요소를 달라고 해도 빈 목록을 돌려줍니다.
        @param texts: 그림에서 글자를 읽는 구현. 화면 요소가 적은 창에서 읽은 글자 줄을 요소로 덧붙입니다.
        @param image_max_bytes: 그림 한 장의 최대 크기(바이트)
        """
        self._grabber = grabber
        self._apps = apps
        self._own = own
        self._elements = elements
        self._texts = texts
        self._image_max_bytes = image_max_bytes

    async def capture(self, arguments: ScreenCaptureArguments) -> ScreenCaptureData:
        """
        화면을 찍습니다.

        @raises ControlError: 찍을 창이 없거나 운영체제가 찍어 주지 않을 때
        """
        try:
            return await asyncio.to_thread(self._capture, arguments)
        except OSError as error:
            reason = error.strerror or type(error).__name__
            detail = _FAILED.format(reason=reason)
            raise ControlError(ControlErrorCode.FAILED, detail) from error

    # ── 무엇을 찍을지 ─────────────────────────────────────────

    def _target(self) -> AppWindow | None:
        """지금 쓰는 창을 고릅니다. 프라이데이의 창과 내려 둔 창은 건너뜁니다."""
        for window in self._apps.windows():
            if self._own.is_own(window.pid, window.title):
                continue
            if self._apps.show_state(window) is WindowShowState.MINIMIZED:
                continue
            return window
        return None

    def _active_surfaces(self, target: AppWindow, surfaces: Sequence[Surface]) -> list[Surface]:
        """지금 쓰는 창과, 그 앞에 뜬 그 창의 메뉴와 대화 상자를 앞에 있는 것부터 모읍니다."""
        # 1) 지금 쓰는 창을 찾습니다. 목록에 없으면 창의 테두리로 만듭니다.
        index = next((at for at, item in enumerate(surfaces) if item.handle == target.handle), None)
        if index is None:
            frame = self._apps.frame(target)
            return [Surface(handle=target.handle, pid=target.pid, rect=frame, title=target.title)]

        # 2) 그 앞의 창을 뒤에서부터 보며, 같은 프로그램의 것이거나 이미 고른 창이 띄운 것을 고릅니다.
        chosen = [surfaces[index]]
        handles = {target.handle}
        for surface in reversed(surfaces[:index]):
            if self._own.is_own(surface.pid, surface.title):
                continue
            if surface.pid == target.pid or surface.owner in handles:
                chosen.insert(0, surface)
                handles.add(surface.handle)
        return chosen

    def _plan(self, arguments: ScreenCaptureArguments) -> _Plan:
        """무엇을 어디까지 찍을지 정합니다."""
        target = self._target()
        surfaces = self._grabber.surfaces()
        active = self._active_surfaces(target, surfaces) if target is not None else []

        # 1) 지금 쓰는 창만 찍을 때: 그 창과 그 창이 띄운 창을 모두 담는 자리.
        if arguments.target is CaptureTarget.ACTIVE_WINDOW:
            if target is None:
                raise ControlError(ControlErrorCode.FAILED, _NO_WINDOW)
            area = union([surface.rect for surface in active])
            return _Plan(area=area, pieces=tuple(active), active=tuple(active), target=target)

        # 2) 모니터 전체를 찍을 때: 지금 쓰는 창이 있는 모니터(없으면 주 모니터).
        monitors = self._grabber.monitors()
        if not monitors:
            raise ControlError(ControlErrorCode.FAILED, _NO_MONITOR)
        area = monitors[0]
        if active:
            area = monitors[area_index(active[-1].rect, monitors)]
        pieces = tuple(
            surface
            for surface in surfaces
            if intersects(surface.rect, area) and not self._own.is_own(surface.pid, surface.title)
        )
        return _Plan(area=area, pieces=pieces, active=tuple(active), target=target)

    # ── 그림 ──────────────────────────────────────────────────

    def _compose(self, plan: _Plan) -> tuple[RawImage, bool]:
        """
        창을 하나씩 찍어 뒤에서부터 겹칩니다.

        @returns: (그림, 프라이데이의 창이 하나도 들어가지 않았는지)
        """
        canvas = blank(plan.area.width, plan.area.height, gray=_BACKGROUND_GRAY)
        is_clean = True
        for surface in reversed(plan.pieces):
            piece = self._grabber.grab_window(surface)
            if piece is None:
                # 따로 찍어 주지 않는 창은 모니터에 보이는 그대로 가져옵니다(위에 뜬 창이 섞일 수 있음).
                piece = self._grabber.grab_area(surface.rect)
                is_clean = False
            paste(
                canvas, piece, surface.rect.left - plan.area.left, surface.rect.top - plan.area.top
            )
        return to_image(canvas), is_clean

    def _encode(self, image: RawImage, max_long_side: int) -> tuple[bytes, RawImage]:
        """그림을 줄여 PNG로 묶습니다. 한도보다 크면 더 줄여서 다시 묶습니다."""
        long_side = max_long_side
        while True:
            small = shrink(image, long_side)
            encoded = encode_png(small)
            if len(encoded) <= self._image_max_bytes or long_side <= _MIN_LONG_SIDE:
                return encoded, small
            long_side = max(_MIN_LONG_SIDE, int(long_side * _SHRINK_STEP))

    # ── 화면 요소 ─────────────────────────────────────────────

    def _read_elements(self, plan: _Plan, limit: int) -> tuple[list[ScreenElement], bool]:
        """지금 쓰는 창과 그 창이 띄운 창에서 화면 요소를 읽어 번호를 붙입니다."""
        if self._elements is None:
            return [], False
        groups: list[tuple[Surface, Sequence[RawElement]]] = []
        for surface in plan.active:
            try:
                found = self._elements.read(surface, limit * _READ_FACTOR)
            except OSError:
                # 요소를 읽지 못해도 그림은 돌려줍니다. 모델은 그림의 자리로 가리킬 수 있습니다.
                logger.warning("화면 요소를 읽지 못했습니다: 창 %d", surface.handle)
                found = []
            groups.append((surface, found))
        return number_elements(groups, plan.area, limit)

    def _read_texts(
        self, image: RawImage, area: ScreenRect, elements: list[ScreenElement], limit: int
    ) -> tuple[list[ScreenElement], bool]:
        """그림에서 글자를 읽어 요소로 덧붙입니다. 읽지 못해도 읽은 요소는 그대로 돌려줍니다."""
        if self._texts is None:
            return elements, False
        try:
            lines = self._texts.read(image)
        except OSError as error:
            logger.warning("그림에서 글자를 읽지 못했습니다: %s", type(error).__name__)
            return elements, False
        return add_text_elements(elements, lines, area, limit)

    def _capture(self, arguments: ScreenCaptureArguments) -> ScreenCaptureData:
        """찍고, 줄이고, 화면 요소를 읽습니다. 다른 스레드에서 돕니다."""
        # 1) 무엇을 찍을지 정합니다.
        plan = self._plan(arguments)

        # 2) 그림을 만듭니다.
        if arguments.skip_own_windows:
            image, is_clean = self._compose(plan)
        else:
            image, is_clean = self._grabber.grab_area(plan.area), False
        encoded, small = self._encode(image, arguments.max_long_side)

        # 3) 화면 요소를 읽습니다.
        elements: list[ScreenElement] = []
        is_cut = False
        if arguments.with_elements:
            elements, is_cut = self._read_elements(plan, arguments.max_elements)
            if len(elements) < _FEW_ELEMENTS and not is_cut:
                elements, is_cut = self._read_texts(
                    image, plan.area, elements, arguments.max_elements
                )

        target = plan.target
        return ScreenCaptureData(
            image=pack_image(encoded),
            image_width=small.width,
            image_height=small.height,
            rect=plan.area,
            app_name=target.app_name if target is not None else None,
            window_title=target.title if target is not None else None,
            elements=elements,
            elements_cut=is_cut,
            without_own_windows=is_clean,
        )
