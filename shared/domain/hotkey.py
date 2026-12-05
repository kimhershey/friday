"""
@file hotkey.py
@description 공용 낱말(CMN) — 전역 단축키의 키 조합을 글로 적는 방법입니다(UI-19).
@module shared.domain.hotkey

"ctrl+alt+m"처럼 보조 키와 키 하나를 `+`로 잇습니다. 설정 화면, 백엔드, 호스트 에이전트가 같은 글을 씁니다.
"""

from dataclasses import dataclass
from enum import StrEnum


class Modifier(StrEnum):
    """보조 키."""

    CTRL = "ctrl"
    ALT = "alt"
    SHIFT = "shift"
    WIN = "win"


# 조합에 적는 보조 키의 순서.
_MODIFIER_ORDER = (Modifier.CTRL, Modifier.ALT, Modifier.SHIFT, Modifier.WIN)

# 글자와 숫자 말고 쓸 수 있는 키의 이름.
NAMED_KEYS: frozenset[str] = frozenset(
    {
        "backspace",
        "delete",
        "end",
        "enter",
        "escape",
        "home",
        "insert",
        "pagedown",
        "pageup",
        "space",
        "tab",
        "up",
        "down",
        "left",
        "right",
        *(f"f{number}" for number in range(1, 13)),
    }
)

KEY_COMBO_MAX_CHARACTERS = 40


class InvalidKeyComboError(ValueError):
    """키 조합의 글이 올바르지 않을 때의 오류."""


@dataclass(frozen=True)
class KeyCombo:
    """
    키 조합 하나.

    @param modifiers: 함께 누르는 보조 키. 하나 이상이어야 합니다.
    @param key: 키 하나. 글자, 숫자, 또는 `NAMED_KEYS`의 이름
    """

    modifiers: frozenset[Modifier]
    key: str

    def to_text(self) -> str:
        """정해진 순서의 글("ctrl+alt+m")로 적습니다."""
        names = [modifier.value for modifier in _MODIFIER_ORDER if modifier in self.modifiers]
        return "+".join([*names, self.key])


def is_key_name(name: str) -> bool:
    """
    단축키에 쓸 수 있는 키의 이름인지 봅니다.

    @param name: 소문자로 적은 키의 이름
    @returns: 영문 글자 하나, 숫자 하나, 또는 이름이 있는 키면 True
    """
    if len(name) == 1:
        return name.isascii() and name.isalnum()
    return name in NAMED_KEYS


def parse_key_combo(text: str) -> KeyCombo:
    """
    "Ctrl+Alt+M" 같은 글을 키 조합으로 읽습니다. 대소문자와 앞뒤 빈칸은 가리지 않습니다.

    @param text: 키 조합의 글
    @returns: 읽은 키 조합
    @raises InvalidKeyComboError: 보조 키가 없거나, 키가 하나가 아니거나, 모르는 이름일 때
    """
    if len(text) > KEY_COMBO_MAX_CHARACTERS:
        raise InvalidKeyComboError("키 조합이 너무 깁니다")
    names = [part.strip().lower() for part in text.split("+")]

    modifiers: set[Modifier] = set()
    keys: list[str] = []
    for name in names:
        if name in Modifier:
            modifiers.add(Modifier(name))
            continue
        keys.append(name)

    # 보조 키 없이 키 하나만 쓰면 평소의 입력을 가로채게 됩니다.
    if not modifiers:
        raise InvalidKeyComboError("보조 키(Ctrl, Alt, Shift, Win)가 하나는 있어야 합니다")
    if len(keys) != 1 or not is_key_name(keys[0]):
        raise InvalidKeyComboError("보조 키 말고 키 하나를 적어야 합니다")
    return KeyCombo(modifiers=frozenset(modifiers), key=keys[0])
