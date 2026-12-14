"""
@file display_options_service.py
@description service 계층 — 설정 창의 화면 탭이 보고 바꾸는 표시 창의 설정(전체 화면 프로그램 위에 띄우기, 화면 캡처에 포함, 마크를 띄울 모니터, 판을 늘 위에 두기)을 맡습니다(UI-12, UX-01).
@module backend.app.services.display_options_service

막과 마크의 창은 호스트 에이전트가 띄웁니다. 이 서비스는 지금 값을 호스트 에이전트에 묻고,
바꿀 때는 호스트 에이전트가 받아들인 값만 settings 테이블에 적어 둡니다. 호스트 에이전트가
다시 붙으면(재시작) 적어 둔 값을 알려 줍니다. 환경변수(FRIDAY_AGENT_DISPLAY_OVER_FULLSCREEN,
FRIDAY_AGENT_DISPLAY_CAPTURE_EXCLUDED, FRIDAY_AGENT_DISPLAY_MARK_MONITOR,
FRIDAY_AGENT_DISPLAY_PANELS_ON_TOP)의 값은 처음 값입니다.
"""

import asyncio
import logging
from typing import Any

from fastapi import status

from backend.app.core.errors import ApiError
from backend.app.schemas.display_options import (
    DisplayOptionsAvailability,
    DisplayOptionsBody,
    DisplayOptionsView,
    MonitorSizeView,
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
from shared.domain.display import MarkMonitor
from shared.protocol.host_control import ControlErrorCode, NoArguments
from shared.protocol.host_display import (
    COMMAND_DISPLAY_OPTIONS_SET,
    COMMAND_DISPLAY_OPTIONS_STATUS,
    DisplayOptionsData,
    DisplayOptionsSetArguments,
)

logger = logging.getLogger(__name__)

# 바꾼 값을 적어 두는 settings 테이블의 키.
DISPLAY_OPTIONS_PREFIX = "display_options."
OVER_FULLSCREEN_KEY = "display_options.over_fullscreen"
CAPTURE_INCLUDED_KEY = "display_options.capture_included"
MARK_MONITOR_KEY = "display_options.mark_monitor"
PANELS_ON_TOP_KEY = "display_options.panels_on_top"

# 호스트 에이전트가 명령을 끝내야 하는 시간(초).
_TIMEOUT_SECONDS = 10.0


def _api_error(error: HostControlError) -> ApiError:
    """호스트 에이전트에 시키지 못한 까닭을 API 오류로 바꿉니다."""
    if isinstance(error, HostUnavailableError):
        return ApiError(status.HTTP_503_SERVICE_UNAVAILABLE, "host_offline", error.detail)
    code = error.code if isinstance(error, HostCommandFailedError) else ControlErrorCode.FAILED
    if code is ControlErrorCode.UNSUPPORTED:
        return ApiError(status.HTTP_409_CONFLICT, "display_options_unsupported", error.detail)
    return ApiError(status.HTTP_502_BAD_GATEWAY, "display_options_change_failed", error.detail)


def _view(data: DisplayOptionsData) -> DisplayOptionsView:
    return DisplayOptionsView(
        availability=DisplayOptionsAvailability.READY,
        over_fullscreen=data.over_fullscreen,
        capture_included=data.capture_included,
        mark_monitor=data.mark_monitor,
        panels_on_top=data.panels_on_top,
        monitors=tuple(
            MonitorSizeView(width=monitor.width, height=monitor.height) for monitor in data.monitors
        ),
    )


def _read_flag(stored: Any) -> bool | None:
    """저장된 값을 켜고 끄는 값으로 읽습니다. 참과 거짓이 아니면 없는 것으로 봅니다."""
    return stored if isinstance(stored, bool) else None


def _read_mark_monitor(stored: Any) -> MarkMonitor | None:
    """저장된 값을 마크를 띄울 모니터로 읽습니다. 아는 낱말이 아니면 없는 것으로 봅니다."""
    if not isinstance(stored, str):
        return None
    try:
        return MarkMonitor(stored)
    except ValueError:
        return None


class DisplayOptionsService:
    """표시 창 설정 서비스."""

    def __init__(
        self,
        *,
        session_factory: SessionFactory,
        control: HostControlService,
        connection: HostConnectionService,
    ) -> None:
        """
        @param session_factory: DB 세션 공장. 바꾼 값을 적어 둡니다.
        @param control: 호스트 에이전트에 명령을 보내는 서비스
        @param connection: 호스트 에이전트 연결. 다시 붙으면 적어 둔 값을 알립니다.
        """
        self._session_factory = session_factory
        self._control = control
        self._restoring: set[asyncio.Task[None]] = set()
        connection.add_connection_listener(self._on_connection_change)

    async def read(self) -> DisplayOptionsView:
        """
        표시 창 설정의 지금 상태를 읽습니다.

        @returns: 호스트 에이전트가 쓰고 있는 값. 호스트 에이전트가 없거나 표시 창 없이 돌면 그렇다고 답합니다.
        @raises ApiError: 호스트 에이전트가 읽다가 실패했을 때(502)
        """
        try:
            data = await self._control.run(
                COMMAND_DISPLAY_OPTIONS_STATUS,
                NoArguments(),
                DisplayOptionsData,
                timeout_seconds=_TIMEOUT_SECONDS,
            )
        except HostUnavailableError:
            return DisplayOptionsView(availability=DisplayOptionsAvailability.HOST_OFFLINE)
        except HostCommandFailedError as error:
            if error.code is ControlErrorCode.UNSUPPORTED:
                return DisplayOptionsView(availability=DisplayOptionsAvailability.UNSUPPORTED)
            raise _api_error(error) from error
        return _view(data)

    async def update(self, body: DisplayOptionsBody) -> DisplayOptionsView:
        """
        표시 창의 설정에서 적은 항목만 바꿉니다. 다시 띄우지 않고 바로 따릅니다(UI-06).

        @param body: 바꿀 항목
        @returns: 바꾼 뒤의 상태
        @raises ApiError: 호스트 에이전트가 없거나(503), 표시 창 없이 돌거나(409), 바꾸다가 실패했을 때(502)
        """
        arguments = DisplayOptionsSetArguments(
            over_fullscreen=body.over_fullscreen,
            capture_included=body.capture_included,
            mark_monitor=body.mark_monitor,
            panels_on_top=body.panels_on_top,
        )

        # 1) 호스트 에이전트가 새 값을 쓰게 합니다.
        try:
            data = await self._control.run(
                COMMAND_DISPLAY_OPTIONS_SET,
                arguments,
                DisplayOptionsData,
                timeout_seconds=_TIMEOUT_SECONDS,
            )
        except HostControlError as error:
            raise _api_error(error) from error

        # 2) 받아들인 값을 적어 둡니다. 호스트 에이전트가 다시 뜨면 이 값을 알려 줍니다.
        async with session_scope(self._session_factory) as session:
            settings = SettingsRepository(session)
            if body.over_fullscreen is not None:
                await settings.set(OVER_FULLSCREEN_KEY, body.over_fullscreen)
            if body.capture_included is not None:
                await settings.set(CAPTURE_INCLUDED_KEY, body.capture_included)
            if body.mark_monitor is not None:
                await settings.set(MARK_MONITOR_KEY, body.mark_monitor.value)
            if body.panels_on_top is not None:
                await settings.set(PANELS_ON_TOP_KEY, body.panels_on_top)
        logger.info(
            "표시 창의 설정을 바꿨습니다 "
            "(over_fullscreen=%s, capture_included=%s, mark_monitor=%s, panels_on_top=%s)",
            data.over_fullscreen,
            data.capture_included,
            data.mark_monitor.value,
            data.panels_on_top,
        )
        return _view(data)

    async def restore(self) -> None:
        """
        적어 둔 표시 창의 설정을 호스트 에이전트에 알립니다. 바꾼 적이 없으면 아무것도 하지 않습니다.

        호스트 에이전트가 받지 않으면(표시 창 없이 돎) 남겨만 둡니다.
        """
        async with session_scope(self._session_factory) as session:
            stored = await SettingsRepository(session).get_by_prefix(DISPLAY_OPTIONS_PREFIX)
        over_fullscreen = _read_flag(stored.get(OVER_FULLSCREEN_KEY))
        capture_included = _read_flag(stored.get(CAPTURE_INCLUDED_KEY))
        mark_monitor = _read_mark_monitor(stored.get(MARK_MONITOR_KEY))
        panels_on_top = _read_flag(stored.get(PANELS_ON_TOP_KEY))
        remembered = (over_fullscreen, capture_included, mark_monitor, panels_on_top)
        if all(value is None for value in remembered):
            return
        arguments = DisplayOptionsSetArguments(
            over_fullscreen=over_fullscreen,
            capture_included=capture_included,
            mark_monitor=mark_monitor,
            panels_on_top=panels_on_top,
        )
        try:
            await self._control.run(
                COMMAND_DISPLAY_OPTIONS_SET,
                arguments,
                DisplayOptionsData,
                timeout_seconds=_TIMEOUT_SECONDS,
            )
        except HostControlError as error:
            logger.info(
                "적어 둔 표시 창의 설정을 호스트 에이전트가 받지 않았습니다: %s", error.detail
            )

    async def aclose(self) -> None:
        """알리던 일을 그만두고 끝나기를 기다립니다."""
        tasks = list(self._restoring)
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)

    def _on_connection_change(self, is_connected: bool) -> None:
        """호스트 에이전트가 붙으면 적어 둔 표시 창의 설정을 알립니다."""
        if not is_connected:
            return
        task = asyncio.get_running_loop().create_task(self._restore_quietly())
        self._restoring.add(task)
        task.add_done_callback(self._restoring.discard)

    async def _restore_quietly(self) -> None:
        try:
            await self.restore()
        except Exception as error:
            # DB를 읽지 못해도 연결은 그대로 둡니다. 호스트 에이전트는 자기 설정의 값을 씁니다.
            logger.warning("적어 둔 표시 창의 설정을 알리지 못했습니다: %s", type(error).__name__)
