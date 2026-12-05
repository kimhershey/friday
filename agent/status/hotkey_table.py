"""
@file hotkey_table.py
@description 상태 표시와 긴급 정지(HST-STAT-02) — 일마다 등록한 단축키를 적어 두고, 바꿀 때 새 키를 먼저 잡은 뒤에 옛 키를 놓습니다.
@module agent.status.hotkey_table

새 키를 다른 프로그램이 쓰고 있어 잡지 못하면 옛 키를 그대로 둡니다(UI-19: 알려 주고 바꾸지 않음).
운영체제에 등록하고 놓는 일은 넘겨받은 함수로 하므로, 이 표는 어느 운영체제에서도 테스트합니다.
"""

from collections.abc import Callable
from dataclasses import dataclass

from agent.status.hotkey_codes import HotkeyCodes
from agent.status.ports import HostCommand

# 운영체제에 단축키 하나를 등록하는 함수. 번호와 값을 받고, 등록했으면 True를 돌려줍니다.
type RegisterKey = Callable[[int, HotkeyCodes], bool]
# 등록한 단축키 하나를 놓는 함수. 번호를 받습니다.
type UnregisterKey = Callable[[int], None]


@dataclass(frozen=True)
class _Entry:
    """등록해 둔 단축키 하나."""

    key_id: int
    codes: HotkeyCodes


class HotkeyTable:
    """일마다의 단축키를 적어 두는 표."""

    def __init__(self, *, register: RegisterKey, unregister: UnregisterKey) -> None:
        """
        @param register: 운영체제에 단축키를 등록하는 함수
        @param unregister: 등록한 단축키를 놓는 함수
        """
        self._register = register
        self._unregister = unregister
        self._entries: dict[HostCommand, _Entry] = {}
        self._next_id = 1

    def set(self, command: HostCommand, codes: HotkeyCodes) -> bool:
        """
        그 일의 단축키를 바꿉니다.

        @param command: 단축키로 시킬 일
        @param codes: 등록할 값
        @returns: 등록했으면 True. 잡지 못했으면 False이고 옛 키는 그대로 둡니다.
        """
        current = self._entries.get(command)
        # 같은 키면 할 일이 없습니다. 다시 등록하면 이미 잡혀 있어 실패합니다.
        if current is not None and current.codes == codes:
            return True

        # 새 키를 먼저 잡습니다. 번호는 다시 쓰지 않습니다.
        key_id = self._next_id
        self._next_id += 1
        if not self._register(key_id, codes):
            return False

        # 잡았으면 옛 키를 놓습니다.
        if current is not None:
            self._unregister(current.key_id)
        self._entries[command] = _Entry(key_id=key_id, codes=codes)
        return True

    def remove(self, command: HostCommand) -> None:
        """
        그 일의 단축키를 놓습니다. 등록한 적이 없으면 아무 일도 없습니다.

        @param command: 단축키를 없앨 일
        """
        entry = self._entries.pop(command, None)
        if entry is not None:
            self._unregister(entry.key_id)

    def command_of(self, key_id: int) -> HostCommand | None:
        """
        눌린 단축키의 번호로 시킬 일을 찾습니다.

        @param key_id: 운영체제가 알려 준 번호
        @returns: 그 번호로 등록한 일. 이미 놓은 번호면 None
        """
        for command, entry in self._entries.items():
            if entry.key_id == key_id:
                return command
        return None

    def clear(self) -> None:
        """등록한 단축키를 모두 놓습니다."""
        for entry in self._entries.values():
            self._unregister(entry.key_id)
        self._entries.clear()
