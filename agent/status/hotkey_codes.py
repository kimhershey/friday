"""
@file hotkey_codes.py
@description 상태 표시와 긴급 정지(HST-STAT-02) — 키 조합을 Windows가 쓰는 보조 키 값과 가상 키 값으로 바꿉니다.
@module agent.status.hotkey_codes

값만 다루는 계산이라 어느 운영체제에서도 돌고 테스트합니다. 실제 등록은 `windows_hotkeys.py`가 합니다.
"""

from dataclasses import dataclass

from shared.domain.hotkey import KeyCombo, Modifier

# RegisterHotKey의 보조 키 값.
_MODIFIER_FLAGS = {
    Modifier.ALT: 0x0001,
    Modifier.CTRL: 0x0002,
    Modifier.SHIFT: 0x0004,
    Modifier.WIN: 0x0008,
}

# 이름이 있는 키의 가상 키 값.
_NAMED_KEY_CODES = {
    "backspace": 0x08,
    "tab": 0x09,
    "enter": 0x0D,
    "escape": 0x1B,
    "space": 0x20,
    "pageup": 0x21,
    "pagedown": 0x22,
    "end": 0x23,
    "home": 0x24,
    "left": 0x25,
    "up": 0x26,
    "right": 0x27,
    "down": 0x28,
    "insert": 0x2D,
    "delete": 0x2E,
}
_F1 = 0x70
_FUNCTION_KEY_COUNT = 12


@dataclass(frozen=True)
class HotkeyCodes:
    """
    Windows에 등록할 값.

    @param modifiers: 보조 키 값을 더한 것
    @param virtual_key: 가상 키 값
    """

    modifiers: int
    virtual_key: int


def hotkey_codes(combo: KeyCombo) -> HotkeyCodes:
    """
    키 조합을 Windows에 등록할 값으로 바꿉니다.

    @param combo: 읽어 둔 키 조합
    @returns: 보조 키 값과 가상 키 값
    """
    modifiers = 0
    for modifier in combo.modifiers:
        modifiers |= _MODIFIER_FLAGS[modifier]
    return HotkeyCodes(modifiers=modifiers, virtual_key=_virtual_key(combo.key))


def _virtual_key(key: str) -> int:
    # 1) 이름이 있는 키
    if key in _NAMED_KEY_CODES:
        return _NAMED_KEY_CODES[key]

    # 2) F1~F12
    is_function_key = len(key) > 1 and key.startswith("f") and key[1:].isdigit()
    if is_function_key and 1 <= int(key[1:]) <= _FUNCTION_KEY_COUNT:
        return _F1 + int(key[1:]) - 1

    # 3) 글자와 숫자는 대문자의 문자 값이 그대로 가상 키 값입니다.
    return ord(key.upper())
