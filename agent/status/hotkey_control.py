"""
@file hotkey_control.py
@description 상태 표시와 긴급 정지(HST-STAT-02) — 백엔드가 시킨 대로 전역 단축키를 알리고 바꿉니다(UI-19).
@module agent.status.hotkey_control

설정 창에서 바꾼 키를 다시 등록합니다. 잡지 못한 키는 바꾸지 않고, 결과에 옛 키를 그대로 적어 알립니다.
"""

from agent.control.ports import ControlError
from agent.status.ports import HostCommand
from agent.status.status_panel import StatusPanel
from shared.domain.hotkey import InvalidKeyComboError, parse_key_combo
from shared.protocol.host_control import ControlErrorCode, NoArguments
from shared.protocol.host_hotkeys import (
    HotkeyAction,
    HotkeyEntry,
    HotkeysSetArguments,
    HotkeysStatusData,
)

# 규약의 일 이름과 상태 패널이 하는 일.
_COMMANDS = {
    HotkeyAction.CALL: HostCommand.CALL,
    HotkeyAction.MUTE: HostCommand.TOGGLE_MUTE,
    HotkeyAction.STOP: HostCommand.EMERGENCY_STOP,
    HotkeyAction.SCREEN_MODE: HostCommand.TOGGLE_SCREEN_MODE,
    HotkeyAction.PANELS: HostCommand.TOGGLE_PANELS,
}


def _normalize(keys: str) -> str:
    """
    키 조합의 글을 정해진 꼴로 고칩니다. 빈 글은 그대로 둡니다.

    @raises ControlError: 키 조합으로 읽을 수 없는 글일 때
    """
    text = keys.strip()
    if text == "":
        return ""
    try:
        return parse_key_combo(text).to_text()
    except InvalidKeyComboError as error:
        raise ControlError(ControlErrorCode.INVALID_ARGUMENTS, str(error)) from error


class HotkeyControl:
    """전역 단축키를 알리고 바꾸는 명령의 처리기."""

    def __init__(self, panel: StatusPanel) -> None:
        """
        @param panel: 단축키를 등록해 둔 상태 패널
        """
        self._panel = panel

    async def status(self, _arguments: NoArguments) -> HotkeysStatusData:
        """지금의 단축키를 알립니다."""
        return self._read()

    async def change(self, arguments: HotkeysSetArguments) -> HotkeysStatusData:
        """
        적은 단축키를 바꾸고, 바꾼 뒤의 상태를 알립니다.

        잡지 못한 키는 오류로 알리지 않습니다. 결과에 옛 키가 그대로 적혀 있으면 바뀌지 않은 것입니다.

        @raises ControlError: 키 조합으로 읽을 수 없는 글이 있을 때(아무것도 바꾸지 않음)
        """
        # 1) 모두 읽을 수 있는 글인지 먼저 봅니다.
        changes = {_COMMANDS[action]: _normalize(keys) for action, keys in arguments.keys.items()}

        # 2) 하나씩 바꿉니다.
        for command, keys in changes.items():
            await self._panel.set_hotkey(command, keys)
        return self._read()

    def _read(self) -> HotkeysStatusData:
        states = self._panel.hotkey_states()
        entries = [
            HotkeyEntry(
                action=action,
                keys=states[command].keys,
                is_registered=states[command].is_registered,
            )
            for action, command in _COMMANDS.items()
            if command in states
        ]
        return HotkeysStatusData(entries=tuple(entries))
