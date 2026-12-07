"""
@file hotkey_settings_service.py
@description service 계층(SVC-HOST) — 전역 단축키를 호스트 에이전트에 묻고 바꾸게 하고, 바꾼 키를 적어 두었다가 다시 붙을 때 알려 줍니다(UI-19).
@module backend.app.services.hotkey_settings_service

단축키를 Windows에 등록하는 일은 호스트 에이전트만 합니다(규칙 7). 다른 프로그램이 쓰는 키처럼
호스트 에이전트가 잡지 못한 키는 적어 두지 않고, 바꾸지 못했다고 알립니다.
"""

import asyncio
import logging

from fastapi import status

from backend.app.core.errors import ApiError
from backend.app.schemas.hotkeys import HotkeyBody, HotkeysAvailability, HotkeysView, HotkeyView
from backend.app.services.host_connection_service import HostConnectionService
from backend.app.services.host_control_service import (
    HostCommandFailedError,
    HostControlError,
    HostControlService,
    HostUnavailableError,
)
from shared.db.engine import SessionFactory, session_scope
from shared.db.repositories.settings_repository import SettingsRepository
from shared.domain.hotkey import InvalidKeyComboError, parse_key_combo
from shared.protocol.host_control import ControlErrorCode, NoArguments
from shared.protocol.host_hotkeys import (
    COMMAND_HOTKEYS_SET,
    COMMAND_HOTKEYS_STATUS,
    HotkeyAction,
    HotkeysSetArguments,
    HotkeysStatusData,
)

logger = logging.getLogger(__name__)

# 바꾼 단축키를 적어 두는 settings 테이블의 키 앞머리. 뒤에 일의 이름이 붙습니다.
HOTKEY_SETTING_PREFIX = "hotkeys."

# 호스트 에이전트가 명령을 끝내야 하는 시간(초).
_TIMEOUT_SECONDS = 10.0


def hotkey_setting_key(action: HotkeyAction) -> str:
    """
    그 일의 단축키를 적어 두는 settings 테이블의 키를 만듭니다.

    @param action: 단축키로 시키는 일
    @returns: "hotkeys.mute" 같은 키
    """
    return f"{HOTKEY_SETTING_PREFIX}{action.value}"


def _normalize(body: HotkeyBody) -> str:
    """
    새 키 조합을 정해진 꼴로 고칩니다.

    @raises ApiError: 키 조합으로 읽을 수 없거나, 긴급 정지를 비우려 할 때(422)
    """
    text = body.keys.strip()
    if text == "":
        if body.action is HotkeyAction.STOP:
            raise ApiError(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                "hotkey_required",
                "긴급 정지 단축키는 비워 둘 수 없습니다",
            )
        return ""
    try:
        return parse_key_combo(text).to_text()
    except InvalidKeyComboError as error:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT, "hotkey_invalid", str(error)
        ) from error


def _api_error(error: HostControlError) -> ApiError:
    """호스트 에이전트에 시키지 못한 까닭을 API 오류로 바꿉니다."""
    if isinstance(error, HostUnavailableError):
        return ApiError(status.HTTP_503_SERVICE_UNAVAILABLE, "host_offline", error.detail)
    code = error.code if isinstance(error, HostCommandFailedError) else ControlErrorCode.FAILED
    if code is ControlErrorCode.UNSUPPORTED:
        return ApiError(status.HTTP_409_CONFLICT, "hotkeys_unsupported", error.detail)
    return ApiError(status.HTTP_502_BAD_GATEWAY, "hotkey_change_failed", error.detail)


def _view(data: HotkeysStatusData) -> HotkeysView:
    hotkeys = tuple(
        HotkeyView(action=entry.action, keys=entry.keys, is_registered=entry.is_registered)
        for entry in data.entries
    )
    return HotkeysView(availability=HotkeysAvailability.READY, hotkeys=hotkeys)


class HotkeySettingsService:
    """전역 단축키 설정 서비스."""

    def __init__(
        self,
        *,
        session_factory: SessionFactory,
        control: HostControlService,
        connection: HostConnectionService,
    ) -> None:
        """
        @param session_factory: DB 세션 공장. 바꾼 단축키를 적어 둡니다.
        @param control: 호스트 에이전트에 명령을 보내는 서비스
        @param connection: 호스트 에이전트 연결. 다시 붙으면 적어 둔 단축키를 알립니다.
        """
        self._session_factory = session_factory
        self._control = control
        self._restoring: set[asyncio.Task[None]] = set()
        connection.add_connection_listener(self._on_connection_change)

    async def read(self) -> HotkeysView:
        """
        전역 단축키의 지금 상태를 읽습니다.

        @returns: 일마다의 단축키. 호스트 에이전트가 없거나 단축키를 쓸 수 없으면 그렇다고 답합니다.
        @raises ApiError: 호스트 에이전트가 읽다가 실패했을 때(502)
        """
        try:
            data = await self._control.run(
                COMMAND_HOTKEYS_STATUS,
                NoArguments(),
                HotkeysStatusData,
                timeout_seconds=_TIMEOUT_SECONDS,
            )
        except HostUnavailableError:
            return HotkeysView(availability=HotkeysAvailability.HOST_OFFLINE)
        except HostCommandFailedError as error:
            if error.code is ControlErrorCode.UNSUPPORTED:
                return HotkeysView(availability=HotkeysAvailability.UNSUPPORTED)
            raise _api_error(error) from error
        return _view(data)

    async def update(self, body: HotkeyBody) -> HotkeysView:
        """
        단축키 하나를 바꿉니다. 호스트 에이전트가 잡지 못한 키는 바꾸지 않습니다.

        @param body: 바꿀 일과 새 키 조합
        @returns: 바꾼 뒤의 상태
        @raises ApiError: 키 조합이 올바르지 않거나(422), 다른 프로그램이나 다른 일이 쓰는 키이거나(409),
            호스트 에이전트가 없거나(503), 단축키를 쓸 수 없거나(409), 바꾸다가 실패했을 때(502)
        """
        keys = _normalize(body)

        # 1) 호스트 에이전트가 새 키를 잡게 합니다.
        try:
            data = await self._control.run(
                COMMAND_HOTKEYS_SET,
                HotkeysSetArguments(keys={body.action: keys}),
                HotkeysStatusData,
                timeout_seconds=_TIMEOUT_SECONDS,
            )
        except HostControlError as error:
            raise _api_error(error) from error

        # 2) 옛 키가 그대로면 잡지 못한 것입니다. 알려 주고 바꾸지 않습니다.
        applied = {entry.action: entry.keys for entry in data.entries}
        if applied.get(body.action) != keys:
            raise ApiError(
                status.HTTP_409_CONFLICT,
                "hotkey_taken",
                "Windows나 다른 프로그램, 또는 다른 동작이 쓰는 키라 바꾸지 않았습니다",
            )

        # 3) 잡은 키를 적어 둡니다. 호스트 에이전트가 다시 뜨면 이 키를 알려 줍니다.
        async with session_scope(self._session_factory) as session:
            await SettingsRepository(session).set(hotkey_setting_key(body.action), keys)
        return _view(data)

    async def restore(self) -> None:
        """
        적어 둔 단축키를 호스트 에이전트에 알립니다. 바꾼 적이 없으면 아무것도 하지 않습니다.

        호스트 에이전트가 받지 않으면(단축키를 쓸 수 없거나 그 사이에 다른 프로그램이 키를 잡음) 남겨만 둡니다.
        """
        stored: dict[HotkeyAction, str] = {}
        async with session_scope(self._session_factory) as session:
            settings = SettingsRepository(session)
            for action in HotkeyAction:
                value = await settings.get(hotkey_setting_key(action))
                if isinstance(value, str):
                    stored[action] = value
        if not stored:
            return
        try:
            data = await self._control.run(
                COMMAND_HOTKEYS_SET,
                HotkeysSetArguments(keys=stored),
                HotkeysStatusData,
                timeout_seconds=_TIMEOUT_SECONDS,
            )
        except HostControlError as error:
            logger.info("적어 둔 단축키를 호스트 에이전트가 받지 않았습니다: %s", error.detail)
            return
        applied = {entry.action: entry.keys for entry in data.entries}
        refused = [action.value for action, keys in stored.items() if applied.get(action) != keys]
        if refused:
            logger.warning("적어 둔 단축키 가운데 등록하지 못한 것이 있습니다: %s", refused)

    async def aclose(self) -> None:
        """알리던 일을 그만두고 끝나기를 기다립니다."""
        tasks = list(self._restoring)
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)

    def _on_connection_change(self, is_connected: bool) -> None:
        """호스트 에이전트가 붙으면 적어 둔 단축키를 알립니다."""
        if not is_connected:
            return
        task = asyncio.get_running_loop().create_task(self._restore_quietly())
        self._restoring.add(task)
        task.add_done_callback(self._restoring.discard)

    async def _restore_quietly(self) -> None:
        try:
            await self.restore()
        except Exception as error:
            # DB를 읽지 못해도 연결은 그대로 둡니다. 호스트 에이전트는 자기 설정의 단축키를 씁니다.
            logger.warning("적어 둔 단축키를 알리지 못했습니다: %s", type(error).__name__)
