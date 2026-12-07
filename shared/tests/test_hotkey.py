"""
@file test_hotkey.py
@description 전역 단축키의 키 조합을 글로 읽고 적는 규칙을 확인합니다(UI-19).
@module shared.tests.test_hotkey
"""

import pytest

from shared.domain.hotkey import InvalidKeyComboError, Modifier, parse_key_combo


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("ctrl+alt+m", "ctrl+alt+m"),
        (" Alt + Ctrl + M ", "ctrl+alt+m"),
        ("Ctrl+Alt+Backspace", "ctrl+alt+backspace"),
        ("win+shift+f12", "shift+win+f12"),
        ("ctrl+1", "ctrl+1"),
    ],
)
def test_key_combos_are_read_and_written_in_one_order(text: str, expected: str) -> None:
    assert parse_key_combo(text).to_text() == expected


def test_modifiers_and_key_are_kept_apart() -> None:
    combo = parse_key_combo("ctrl+alt+h")

    assert combo.modifiers == frozenset({Modifier.CTRL, Modifier.ALT})
    assert combo.key == "h"


@pytest.mark.parametrize(
    "text",
    ["", "m", "f5", "ctrl", "ctrl+alt", "ctrl+m+n", "ctrl+unknown", "ctrl+한", "ctrl+" + "a" * 60],
)
def test_bad_key_combos_are_refused(text: str) -> None:
    with pytest.raises(InvalidKeyComboError):
        parse_key_combo(text)
