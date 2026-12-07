"""
@file test_hotkeys.py
@description 전역 단축키(HST-STAT-02)의 값 계산과 등록 표를 확인합니다. 새 키를 잡지 못하면 옛 키를 그대로 두는지 봅니다(UI-19).
@module agent.tests.test_hotkeys

운영체제에 등록하는 일은 가짜 함수로 대신합니다.
"""

import pytest

from agent.status.hotkey_codes import HotkeyCodes, hotkey_codes
from agent.status.hotkey_table import HotkeyTable
from agent.status.ports import HostCommand
from agent.status.windows_hotkeys import build_hotkey_registrar
from shared.domain.hotkey import NAMED_KEYS, parse_key_combo

_ALT = 0x0001
_CTRL = 0x0002
_SHIFT = 0x0004
_WIN = 0x0008


@pytest.mark.parametrize(
    ("keys", "expected"),
    [
        ("ctrl+alt+f", HotkeyCodes(modifiers=_CTRL | _ALT, virtual_key=0x46)),
        ("ctrl+alt+backspace", HotkeyCodes(modifiers=_CTRL | _ALT, virtual_key=0x08)),
        ("ctrl+shift+1", HotkeyCodes(modifiers=_CTRL | _SHIFT, virtual_key=0x31)),
        ("win+f1", HotkeyCodes(modifiers=_WIN, virtual_key=0x70)),
        ("alt+f12", HotkeyCodes(modifiers=_ALT, virtual_key=0x7B)),
        ("ctrl+pagedown", HotkeyCodes(modifiers=_CTRL, virtual_key=0x22)),
    ],
)
def test_key_combinations_become_windows_values(keys: str, expected: HotkeyCodes) -> None:
    assert hotkey_codes(parse_key_combo(keys)) == expected


def test_every_named_key_has_its_own_value() -> None:
    values = {
        name: hotkey_codes(parse_key_combo(f"ctrl+{name}")).virtual_key for name in NAMED_KEYS
    }

    assert len(set(values.values())) == len(NAMED_KEYS)
    # 글자의 값(대문자의 문자 값)으로 잘못 떨어진 이름이 없어야 합니다.
    assert all(value < 0x30 or value >= 0x70 for value in values.values())


class _System:
    """단축키를 등록하고 놓는 가짜 운영체제."""

    def __init__(self) -> None:
        self.registered: dict[int, HotkeyCodes] = {}
        self.taken: set[HotkeyCodes] = set()
        self.log: list[str] = []

    def register(self, key_id: int, codes: HotkeyCodes) -> bool:
        # 다른 프로그램이 쓰는 키와 이미 잡은 키는 잡지 못합니다.
        if codes in self.taken or codes in self.registered.values():
            self.log.append(f"refuse {key_id}")
            return False
        self.registered[key_id] = codes
        self.log.append(f"register {key_id}")
        return True

    def unregister(self, key_id: int) -> None:
        del self.registered[key_id]
        self.log.append(f"unregister {key_id}")


def _codes(keys: str) -> HotkeyCodes:
    return hotkey_codes(parse_key_combo(keys))


def _table(system: _System) -> HotkeyTable:
    return HotkeyTable(register=system.register, unregister=system.unregister)


def test_registered_keys_lead_to_their_commands() -> None:
    system = _System()
    table = _table(system)

    assert table.set(HostCommand.TOGGLE_MUTE, _codes("ctrl+alt+m"))
    assert table.set(HostCommand.EMERGENCY_STOP, _codes("ctrl+alt+backspace"))

    assert table.command_of(1) is HostCommand.TOGGLE_MUTE
    assert table.command_of(2) is HostCommand.EMERGENCY_STOP
    assert table.command_of(3) is None


def test_a_new_key_is_taken_before_the_old_one_is_released() -> None:
    system = _System()
    table = _table(system)
    table.set(HostCommand.TOGGLE_MUTE, _codes("ctrl+alt+m"))

    assert table.set(HostCommand.TOGGLE_MUTE, _codes("ctrl+alt+n"))

    assert system.log == ["register 1", "register 2", "unregister 1"]
    assert table.command_of(1) is None
    assert table.command_of(2) is HostCommand.TOGGLE_MUTE


def test_a_key_that_cannot_be_taken_leaves_the_old_one() -> None:
    system = _System()
    system.taken.add(_codes("ctrl+alt+n"))
    table = _table(system)
    table.set(HostCommand.TOGGLE_MUTE, _codes("ctrl+alt+m"))

    assert not table.set(HostCommand.TOGGLE_MUTE, _codes("ctrl+alt+n"))

    assert table.command_of(1) is HostCommand.TOGGLE_MUTE
    assert system.registered == {1: _codes("ctrl+alt+m")}


def test_setting_the_same_key_again_does_nothing() -> None:
    system = _System()
    table = _table(system)
    table.set(HostCommand.CALL, _codes("ctrl+alt+f"))

    assert table.set(HostCommand.CALL, _codes("ctrl+alt+f"))

    assert system.log == ["register 1"]


def test_a_key_another_command_uses_is_refused() -> None:
    system = _System()
    table = _table(system)
    table.set(HostCommand.CALL, _codes("ctrl+alt+f"))

    assert not table.set(HostCommand.TOGGLE_MUTE, _codes("ctrl+alt+f"))

    assert table.command_of(1) is HostCommand.CALL


def test_removing_releases_only_that_key() -> None:
    system = _System()
    table = _table(system)
    table.set(HostCommand.CALL, _codes("ctrl+alt+f"))
    table.set(HostCommand.TOGGLE_MUTE, _codes("ctrl+alt+m"))

    table.remove(HostCommand.CALL)
    # 등록한 적이 없는 일은 놓을 것이 없습니다.
    table.remove(HostCommand.TOGGLE_SCREEN_MODE)

    assert system.registered == {2: _codes("ctrl+alt+m")}
    assert table.command_of(1) is None
    # 놓은 키는 다른 일이 다시 잡을 수 있습니다.
    assert table.set(HostCommand.TOGGLE_SCREEN_MODE, _codes("ctrl+alt+f"))


def test_clearing_releases_every_key() -> None:
    system = _System()
    table = _table(system)
    table.set(HostCommand.CALL, _codes("ctrl+alt+f"))
    table.set(HostCommand.TOGGLE_MUTE, _codes("ctrl+alt+m"))

    table.clear()

    assert system.registered == {}
    assert table.command_of(1) is None


def test_there_is_no_registrar_outside_windows() -> None:
    assert build_hotkey_registrar() is None
