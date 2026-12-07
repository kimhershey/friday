"""
@file startup_service.py
@description service 계층(SVC-HOST) — 자동 시작과 깨우기 타이머를 호스트 에이전트에 묻고 바꾸게 하고, 시작할 때의 화면 모드를 적어 둡니다(UI-18, PW-03, PW-05).
@module backend.app.services.startup_service

Windows의 설정(로그온 작업, 전원 설정, 자동 로그인)은 호스트 에이전트만 다룹니다(규칙 7).
시작할 때의 화면 모드는 settings 테이블에 적고, 첫 설정을 마친 뒤부터 백엔드가 뜰 때 입힙니다.
첫 설정을 마치기 전에는 첫 설정 화면이 주 화면을 대신하므로 입히지 않습니다.
"""

import logging

from fastapi import status
from sqlalchemy.exc import SQLAlchemyError

from backend.app.core.errors import ApiError
from backend.app.schemas.startup import StartupAvailability, StartupBody, StartupView
from backend.app.services.host_control_service import (
    HostCommandFailedError,
    HostControlError,
    HostControlService,
    HostUnavailableError,
)
from backend.app.services.setup_service import SETUP_COMPLETED_SETTING_KEY
from shared.db.engine import SessionFactory, session_scope
from shared.db.repositories.settings_repository import SettingsRepository
from shared.domain.display import ScreenMode
from shared.protocol.host_control import ControlErrorCode, NoArguments
from shared.protocol.host_startup import (
    COMMAND_STARTUP_SET,
    COMMAND_STARTUP_STATUS,
    StartupSetArguments,
    StartupStatusData,
)

logger = logging.getLogger(__name__)

# 시작할 때의 화면 모드를 적어 두는 settings 테이블의 키.
START_MODE_SETTING_KEY = "display.start_mode"
# 고른 적이 없을 때의 모드: 트레이에서 기다리는 최소화·음성 모드(UI-13).
DEFAULT_START_MODE = ScreenMode.MINIMIZED

# 호스트 에이전트가 명령을 끝내야 하는 시간(초). schtasks와 powercfg를 부르는 시간입니다.
_STATUS_TIMEOUT_SECONDS = 15.0
_CHANGE_TIMEOUT_SECONDS = 30.0


def _parse_mode(value: object) -> ScreenMode:
    """저장된 값에서 화면 모드를 읽습니다. 없거나 모르는 값이면 기본 모드입니다."""
    if not isinstance(value, str):
        return DEFAULT_START_MODE
    try:
        return ScreenMode(value)
    except ValueError:
        return DEFAULT_START_MODE


def _api_error(error: HostControlError) -> ApiError:
    """호스트 에이전트에 시키지 못한 까닭을 API 오류로 바꿉니다."""
    if isinstance(error, HostUnavailableError):
        return ApiError(status.HTTP_503_SERVICE_UNAVAILABLE, "host_offline", error.detail)
    code = error.code if isinstance(error, HostCommandFailedError) else ControlErrorCode.FAILED
    if code is ControlErrorCode.UNSUPPORTED:
        return ApiError(status.HTTP_409_CONFLICT, "startup_unsupported", error.detail)
    return ApiError(status.HTTP_502_BAD_GATEWAY, "startup_change_failed", error.detail)


class StartupService:
    """자동 시작 서비스."""

    def __init__(self, *, session_factory: SessionFactory, control: HostControlService) -> None:
        """
        @param session_factory: DB 세션 공장. 시작할 때의 화면 모드를 적어 둡니다.
        @param control: 호스트 에이전트에 명령을 보내는 서비스
        """
        self._session_factory = session_factory
        self._control = control

    async def read(self) -> StartupView:
        """
        자동 시작에 얽힌 설정의 지금 상태를 읽습니다.

        @returns: Windows의 설정과 시작할 때의 화면 모드. 호스트 에이전트가 없거나 Windows가 아니면 그렇다고 답합니다.
        @raises ApiError: 호스트 에이전트가 읽다가 실패했을 때(502)
        """
        start_mode = await self._read_start_mode()
        try:
            data = await self._control.run(
                COMMAND_STARTUP_STATUS,
                NoArguments(),
                StartupStatusData,
                timeout_seconds=_STATUS_TIMEOUT_SECONDS,
            )
        except HostUnavailableError:
            return StartupView(availability=StartupAvailability.HOST_OFFLINE, start_mode=start_mode)
        except HostCommandFailedError as error:
            if error.code is ControlErrorCode.UNSUPPORTED:
                return StartupView(
                    availability=StartupAvailability.UNSUPPORTED, start_mode=start_mode
                )
            raise _api_error(error) from error
        return self._view(data, start_mode)

    async def update(self, body: StartupBody) -> StartupView:
        """
        적은 설정을 바꿉니다.

        @param body: 바꿀 설정. 적지 않은 것은 그대로 둡니다.
        @returns: 바꾼 뒤의 상태
        @raises ApiError: Windows의 설정을 바꾸려는데 호스트 에이전트가 없거나(503),
            Windows가 아니거나(409), Windows가 받아들이지 않았을 때(502)
        """
        # 1) 시작할 때의 화면 모드는 백엔드가 적어 둡니다.
        if body.start_mode is not None:
            async with session_scope(self._session_factory) as session:
                await SettingsRepository(session).set(START_MODE_SETTING_KEY, body.start_mode.value)

        # 2) Windows의 설정은 호스트 에이전트가 바꿉니다.
        if body.autostart is None and body.wake_timers is None:
            return await self.read()
        try:
            data = await self._control.run(
                COMMAND_STARTUP_SET,
                StartupSetArguments(autostart=body.autostart, wake_timers=body.wake_timers),
                StartupStatusData,
                timeout_seconds=_CHANGE_TIMEOUT_SECONDS,
            )
        except HostControlError as error:
            raise _api_error(error) from error
        return self._view(data, await self._read_start_mode())

    async def read_boot_mode(self) -> ScreenMode | None:
        """
        백엔드가 뜰 때 입힐 화면 모드를 읽습니다.

        DB에 닿지 못해도 백엔드는 떠야 하므로, 읽지 못하면 화면 모드를 그대로 둡니다.

        @returns: 시작할 때의 화면 모드. 첫 설정을 아직 마치지 않았거나 읽지 못했으면 None(그대로 둠)
        """
        try:
            async with session_scope(self._session_factory) as session:
                settings = SettingsRepository(session)
                if await settings.get(SETUP_COMPLETED_SETTING_KEY) is None:
                    return None
                return _parse_mode(await settings.get(START_MODE_SETTING_KEY))
        except (SQLAlchemyError, OSError):
            logger.warning("시작할 때의 화면 모드를 읽지 못했습니다. 화면 모드를 그대로 둡니다")
            return None

    async def _read_start_mode(self) -> ScreenMode:
        async with session_scope(self._session_factory) as session:
            return _parse_mode(await SettingsRepository(session).get(START_MODE_SETTING_KEY))

    @staticmethod
    def _view(data: StartupStatusData, start_mode: ScreenMode) -> StartupView:
        return StartupView(
            availability=StartupAvailability.READY,
            autostart=data.autostart,
            wake_timers=data.wake_timers,
            auto_login=data.auto_login,
            start_mode=start_mode,
        )
