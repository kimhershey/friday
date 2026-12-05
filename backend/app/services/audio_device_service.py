"""
@file audio_device_service.py
@description service 계층(SVC-HOST) — 호스트 에이전트의 소리 장치를 보고, 쓸 장치를 바꾸고, 시험 소리를 내게 합니다(UI-18).
@module backend.app.services.audio_device_service

소리 장치는 호스트 에이전트만 다룹니다. 이 서비스는 호스트 제어 서비스를 거쳐 묻고 시킵니다(규칙 7).
고른 장치는 settings 테이블에 적어 두고, 호스트 에이전트가 다시 붙을 때마다 알려 줍니다.
적어 둔 장치가 그 사이에 사라졌으면 호스트 에이전트가 받지 않고 자기 설정의 장치를 그대로 씁니다.
"""

import asyncio
import logging

from fastapi import status

from backend.app.core.errors import ApiError
from backend.app.schemas.audio_devices import (
    AudioAvailability,
    AudioDevicesBody,
    AudioDevicesView,
    AudioTestToneView,
)
from backend.app.services.host_connection_service import HostConnectionService
from backend.app.services.host_control_service import (
    HostCommandFailedError,
    HostControlError,
    HostControlService,
    HostUnavailableError,
)
from shared.db.engine import SessionFactory, session_scope
from shared.db.repositories.settings_repository import SettingsRepository
from shared.protocol.host_audio import (
    COMMAND_AUDIO_SELECT,
    COMMAND_AUDIO_STATUS,
    COMMAND_AUDIO_TEST_TONE,
    AudioSelectArguments,
    AudioStatusData,
    AudioTestToneData,
)
from shared.protocol.host_control import ControlErrorCode, NoArguments

logger = logging.getLogger(__name__)

# 고른 장치를 적어 두는 settings 테이블의 키. 값은 장치의 이름이고, 빈 글은 운영체제의 기본 장치입니다.
AUDIO_INPUT_SETTING_KEY = "audio.input_device"
AUDIO_OUTPUT_SETTING_KEY = "audio.output_device"

# 호스트 에이전트가 명령을 끝내야 하는 시간(초). 장치를 여는 데 몇 초가 걸릴 수 있습니다.
_STATUS_TIMEOUT_SECONDS = 5.0
_SELECT_TIMEOUT_SECONDS = 10.0
_TEST_TONE_TIMEOUT_SECONDS = 10.0


def _unavailable(error: HostControlError) -> ApiError:
    """호스트 에이전트에 시키지 못한 까닭을 API 오류로 바꿉니다."""
    if isinstance(error, HostUnavailableError):
        return ApiError(status.HTTP_503_SERVICE_UNAVAILABLE, "host_offline", error.detail)
    code = error.code if isinstance(error, HostCommandFailedError) else ControlErrorCode.FAILED
    if code is ControlErrorCode.UNSUPPORTED:
        return ApiError(status.HTTP_409_CONFLICT, "audio_unavailable", error.detail)
    if code is ControlErrorCode.INVALID_ARGUMENTS:
        return ApiError(status.HTTP_422_UNPROCESSABLE_CONTENT, "audio_device_unknown", error.detail)
    return ApiError(status.HTTP_502_BAD_GATEWAY, "audio_device_failed", error.detail)


def _view(data: AudioStatusData) -> AudioDevicesView:
    return AudioDevicesView(
        availability=AudioAvailability.READY,
        inputs=list(data.inputs),
        outputs=list(data.outputs),
        input=data.input,
        output=data.output,
        microphone_open=data.microphone_open,
        microphone_level=data.microphone_level,
    )


class AudioDeviceService:
    """소리 장치 서비스."""

    def __init__(
        self,
        *,
        session_factory: SessionFactory,
        control: HostControlService,
        connection: HostConnectionService,
    ) -> None:
        """
        @param session_factory: DB 세션 공장. 고른 장치를 적어 둡니다.
        @param control: 호스트 에이전트에 명령을 보내는 서비스
        @param connection: 호스트 에이전트 연결. 다시 붙을 때 적어 둔 장치를 알려 주려고 듣습니다.
        """
        self._session_factory = session_factory
        self._control = control
        self._restoring: set[asyncio.Task[None]] = set()
        connection.add_connection_listener(self._on_connection_change)

    async def read(self) -> AudioDevicesView:
        """
        소리 장치의 지금 상태를 읽습니다.

        @returns: 장치의 목록과 고른 장치, 마이크의 상태. 호스트 에이전트가 없거나 소리 장치 없이 돌면 그렇다고 답합니다.
        @raises ApiError: 호스트 에이전트가 읽다가 실패했을 때(502)
        """
        try:
            data = await self._control.run(
                COMMAND_AUDIO_STATUS,
                NoArguments(),
                AudioStatusData,
                timeout_seconds=_STATUS_TIMEOUT_SECONDS,
            )
        except HostUnavailableError:
            return AudioDevicesView(availability=AudioAvailability.HOST_OFFLINE)
        except HostCommandFailedError as error:
            if error.code is ControlErrorCode.UNSUPPORTED:
                return AudioDevicesView(availability=AudioAvailability.NO_AUDIO)
            raise _unavailable(error) from error
        return _view(data)

    async def select(self, body: AudioDevicesBody) -> AudioDevicesView:
        """
        쓸 장치를 바꾸고 적어 둡니다.

        @param body: 바꿀 장치. 적지 않은 쪽은 그대로 둡니다.
        @returns: 바꾼 뒤의 상태
        @raises ApiError: 호스트 에이전트가 없거나(503), 소리 장치 없이 돌거나(409),
            그런 장치가 없거나(422), 장치를 열지 못했을 때(502)
        """
        # 1) 호스트 에이전트가 먼저 바꿉니다. 열리지 않는 장치는 적어 두지 않습니다.
        try:
            data = await self._control.run(
                COMMAND_AUDIO_SELECT,
                AudioSelectArguments(input=body.input, output=body.output),
                AudioStatusData,
                timeout_seconds=_SELECT_TIMEOUT_SECONDS,
            )
        except HostControlError as error:
            raise _unavailable(error) from error

        # 2) 바꾼 것만 적어 둡니다.
        async with session_scope(self._session_factory) as session:
            settings = SettingsRepository(session)
            if body.input is not None:
                await settings.set(AUDIO_INPUT_SETTING_KEY, body.input)
            if body.output is not None:
                await settings.set(AUDIO_OUTPUT_SETTING_KEY, body.output)
        return _view(data)

    async def play_test_tone(self) -> AudioTestToneView:
        """
        고른 스피커로 시험 소리를 내게 합니다. 소리가 다 난 뒤에 돌아옵니다.

        @returns: 낸 소리의 길이
        @raises ApiError: 호스트 에이전트가 없거나(503), 소리 장치 없이 돌거나(409), 소리를 내지 못했을 때(502)
        """
        try:
            data = await self._control.run(
                COMMAND_AUDIO_TEST_TONE,
                NoArguments(),
                AudioTestToneData,
                timeout_seconds=_TEST_TONE_TIMEOUT_SECONDS,
            )
        except HostControlError as error:
            raise _unavailable(error) from error
        return AudioTestToneView(seconds=data.seconds)

    async def restore(self) -> None:
        """
        적어 둔 장치를 호스트 에이전트에 알립니다. 고른 적이 없으면 아무것도 하지 않습니다.

        호스트 에이전트가 받지 않으면(장치가 사라졌거나 소리 장치 없이 돎) 남겨만 둡니다.
        """
        async with session_scope(self._session_factory) as session:
            settings = SettingsRepository(session)
            stored_input = await settings.get(AUDIO_INPUT_SETTING_KEY)
            stored_output = await settings.get(AUDIO_OUTPUT_SETTING_KEY)
        arguments = AudioSelectArguments(
            input=stored_input if isinstance(stored_input, str) else None,
            output=stored_output if isinstance(stored_output, str) else None,
        )
        if arguments.input is None and arguments.output is None:
            return
        try:
            await self._control.run(
                COMMAND_AUDIO_SELECT,
                arguments,
                AudioStatusData,
                timeout_seconds=_SELECT_TIMEOUT_SECONDS,
            )
        except HostControlError as error:
            logger.info("적어 둔 소리 장치를 호스트 에이전트가 받지 않았습니다: %s", error.detail)

    async def aclose(self) -> None:
        """알리던 일을 그만두고 끝나기를 기다립니다."""
        tasks = list(self._restoring)
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)

    def _on_connection_change(self, is_connected: bool) -> None:
        """호스트 에이전트가 붙으면 적어 둔 장치를 알립니다."""
        if not is_connected:
            return
        task = asyncio.get_running_loop().create_task(self._restore_quietly())
        self._restoring.add(task)
        task.add_done_callback(self._restoring.discard)

    async def _restore_quietly(self) -> None:
        try:
            await self.restore()
        except Exception as error:
            # DB를 읽지 못해도 연결은 그대로 둡니다. 호스트 에이전트는 자기 설정의 장치를 씁니다.
            logger.warning("적어 둔 소리 장치를 알리지 못했습니다: %s", type(error).__name__)
