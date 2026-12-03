"""
@file windows_element_reader.py
@description 화면(HST-SCR-02) — Windows의 UI 자동화로 창 안의 단추, 메뉴, 입력 칸 같은 화면 요소를 읽습니다(VI-02).
@module agent.screen.windows_element_reader

Windows에서만 씁니다. 다른 운영체제에서는 이 모듈에 구현이 없습니다(`build_element_reader`가 None을 내줌).
요소의 이름, 종류, 자리, 쓸 수 있는지만 읽습니다. 입력 칸에 적힌 값은 읽지 않습니다.
"""

import sys

from agent.screen.ports import ElementReader
from shared.protocol.host_screen import ElementKind

# UI 자동화의 컨트롤 종류 번호와, 그것을 옮긴 화면 요소의 종류. 여기에 없는 종류는 읽지 않습니다.
_KIND_BY_CONTROL_TYPE: dict[int, ElementKind] = {
    50000: ElementKind.BUTTON,  # Button
    50031: ElementKind.BUTTON,  # SplitButton
    50002: ElementKind.CHECKBOX,  # CheckBox
    50003: ElementKind.COMBO_BOX,  # ComboBox
    50004: ElementKind.INPUT,  # Edit
    50030: ElementKind.INPUT,  # Document (메모장과 문서 편집기의 본문)
    50005: ElementKind.LINK,  # Hyperlink
    50007: ElementKind.LIST_ITEM,  # ListItem
    50029: ElementKind.LIST_ITEM,  # DataItem
    50011: ElementKind.MENU_ITEM,  # MenuItem
    50013: ElementKind.RADIO,  # RadioButton
    50015: ElementKind.SLIDER,  # Slider
    50019: ElementKind.TAB,  # TabItem
    50024: ElementKind.TREE_ITEM,  # TreeItem
}


def kind_of(control_type: int) -> ElementKind | None:
    """
    UI 자동화의 컨트롤 종류 번호를 화면 요소의 종류로 옮깁니다.

    @param control_type: 컨트롤 종류 번호
    @returns: 화면 요소의 종류. 읽지 않는 종류면 None
    """
    return _KIND_BY_CONTROL_TYPE.get(control_type)


def control_types() -> tuple[int, ...]:
    """읽을 컨트롤 종류 번호를 늘 같은 순서로 내줍니다."""
    return tuple(sorted(_KIND_BY_CONTROL_TYPE))


def build_element_reader() -> ElementReader | None:
    """
    이 운영체제에서 화면 요소를 읽는 구현을 만듭니다.

    @returns: Windows면 구현, 그 밖이면 None(화면 요소 없이 그림만 돌려줌)
    """
    # 운영체제를 가르는 갈래는 둘 다 적어야 타입 검사가 양쪽 운영체제에서 통과합니다.
    if sys.platform == "win32":
        return WindowsElementReader()
    else:
        return None


if sys.platform == "win32":
    import threading
    from typing import Any

    import comtypes
    import comtypes.client

    from agent.screen.ports import RawElement, Surface
    from shared.protocol.host_control import ScreenRect

    _UIA_LIBRARY = "UIAutomationCore.dll"
    _UIA_BOUNDING_RECTANGLE = 30001
    _UIA_CONTROL_TYPE = 30003
    _UIA_NAME = 30005
    _UIA_IS_ENABLED = 30010
    _UIA_IS_OFFSCREEN = 30022
    _CACHED_PROPERTIES = (
        _UIA_BOUNDING_RECTANGLE,
        _UIA_CONTROL_TYPE,
        _UIA_NAME,
        _UIA_IS_ENABLED,
        _UIA_IS_OFFSCREEN,
    )
    _TREE_SCOPE_DESCENDANTS = 4

    _com_state = threading.local()

    def _ensure_com() -> None:
        """이 스레드에서 COM을 쓸 수 있게 합니다. 스레드마다 한 번만 합니다."""
        if not getattr(_com_state, "is_ready", False):
            comtypes.CoInitialize()
            _com_state.is_ready = True

    def _automation() -> Any:
        """UI 자동화의 진입 객체를 만듭니다. COM 객체는 만든 스레드에서만 쓰므로 부를 때마다 만듭니다."""
        _ensure_com()
        comtypes.client.GetModule(_UIA_LIBRARY)
        from comtypes.gen import UIAutomationClient

        return comtypes.client.CreateObject(
            UIAutomationClient.CUIAutomation, interface=UIAutomationClient.IUIAutomation
        )

    def _kinds_condition(automation: Any) -> Any:
        """읽을 컨트롤 종류 가운데 하나에 맞는 요소만 고르는 조건을 만듭니다."""
        condition: Any = None
        for control_type in control_types():
            one = automation.CreatePropertyCondition(_UIA_CONTROL_TYPE, control_type)
            condition = one if condition is None else automation.CreateOrCondition(condition, one)
        return condition

    def _to_element(found: Any) -> RawElement | None:
        """찾은 요소 하나를 읽어 옮깁니다. 읽지 않는 종류면 None."""
        kind = kind_of(int(found.CachedControlType))
        if kind is None:
            return None
        bounds = found.CachedBoundingRectangle
        rect = ScreenRect(
            left=int(bounds.left),
            top=int(bounds.top),
            width=max(0, int(bounds.right - bounds.left)),
            height=max(0, int(bounds.bottom - bounds.top)),
        )
        return RawElement(
            kind=kind,
            name=str(found.CachedName or ""),
            rect=rect,
            is_enabled=bool(found.CachedIsEnabled),
            is_offscreen=bool(found.CachedIsOffscreen),
        )

    class WindowsElementReader:
        """Windows의 UI 자동화로 화면 요소를 읽는 구현."""

        def read(self, surface: Surface, limit: int) -> list[RawElement]:
            """창 안의 요소를 한 번에 찾아 필요한 값만 읽습니다."""
            try:
                # 1) 필요한 값을 한 번에 받아 오게 해서 요소마다 프로그램에 묻지 않게 합니다.
                automation = _automation()
                cache = automation.CreateCacheRequest()
                for property_id in _CACHED_PROPERTIES:
                    cache.AddProperty(property_id)

                # 2) 창 안에서 읽을 종류의 요소를 모두 찾습니다.
                root = automation.ElementFromHandle(surface.handle)
                found = root.FindAllBuildCache(
                    _TREE_SCOPE_DESCENDANTS, _kinds_condition(automation), cache
                )

                # 3) 한도까지만 옮깁니다.
                elements: list[RawElement] = []
                for index in range(int(found.Length)):
                    if len(elements) >= limit:
                        break
                    element = _to_element(found.GetElement(index))
                    if element is not None:
                        elements.append(element)
                return elements
            except comtypes.COMError as error:
                raise OSError("화면 요소를 읽지 못했습니다.") from error
