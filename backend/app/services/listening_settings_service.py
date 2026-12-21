"""
@file listening_settings_service.py
@description service 계층 — 설정 창의 음성 탭이 보고 바꾸는 듣기 설정(호출어 감도, 대답한 뒤 이어서 듣는 시간, 말하는 동안 다른 소리 낮추기)을 맡습니다(UI-06, VR-17).
@module backend.app.services.listening_settings_service

호출어와 말소리는 호스트 에이전트가 듣습니다. 이 서비스는 지금 값을 호스트 에이전트에 묻고,
바꿀 때는 호스트 에이전트가 받아들인 값만 settings 테이블에 적어 둡니다. 호스트 에이전트가
다시 붙으면(재시작) 적어 둔 값을 알려 줍니다. 첫 설정을 마치기 전에는 호출 연습도 켜 두고,
마치면 끕니다(UI-18). 환경변수(FRIDAY_AGENT_VOICE_FOLLOW_UP_SECONDS,
FRIDAY_AGENT_WAKE_VAD_THRESHOLD)의 값은 처음 값이고, 감도 "보통"의 기준입니다.
"""

import asyncio
import logging
from typing import Any

from fastapi import status

from backend.app.core.errors import ApiError
from backend.app.schemas.listening_settings import (
    ListeningAvailability,
    ListeningSettingsBody,
    ListeningSettingsView,
)
from backend.app.services.host_connection_service import HostConnectionService
from backend.app.services.host_control_service import (
    HostCommandFailedError,
    HostControlError,
    HostControlService,
    HostUnavailableError,
)
from backend.app.services.setup_service import SETUP_COMPLETED_SETTING_KEY
from shared.db.engine import SessionFactory, session_scope
from shared.db.repositories.settings_repository import SettingsRepository
from shared.domain.listening import (
    FOLLOW_UP_CHOICES,
    SPEECH_THRESHOLD_MAX,
    SPEECH_THRESHOLD_MIN,
    WakeMatch,
    WakeSensitivity,
)
from shared.protocol.host_control import ControlErrorCode, NoArguments
from shared.protocol.host_listening import (
    COMMAND_LISTENING_SET,
    COMMAND_LISTENING_STATUS,
    ListeningSetArguments,
    ListeningStatusData,
)

logger = logging.getLogger(__name__)

# 바꾼 값을 적어 두는 settings 테이블의 키.
LISTENING_SETTING_PREFIX = "listening."
SENSITIVITY_KEY = "listening.wake_sensitivity"
FOLLOW_UP_KEY = "listening.follow_up_seconds"
OTHER_SOUNDS_KEY = "listening.lowers_other_sounds"
THRESHOLD_KEY = "listening.speech_threshold"
MATCH_KEY = "listening.wake_match"
SPEECH_END_KEY = "listening.adapts_speech_end"

# 호스트 에이전트가 명령을 끝내야 하는 시간(초).
_TIMEOUT_SECONDS = 10.0


def _api_error(error: HostControlError) -> ApiError:
    """호스트 에이전트에 시키지 못한 까닭을 API 오류로 바꿉니다."""
    if isinstance(error, HostUnavailableError):
        return ApiError(status.HTTP_503_SERVICE_UNAVAILABLE, "host_offline", error.detail)
    code = error.code if isinstance(error, HostCommandFailedError) else ControlErrorCode.FAILED
    if code is ControlErrorCode.UNSUPPORTED:
        return ApiError(status.HTTP_409_CONFLICT, "listening_unsupported", error.detail)
    return ApiError(status.HTTP_502_BAD_GATEWAY, "listening_change_failed", error.detail)


def _view(data: ListeningStatusData) -> ListeningSettingsView:
    return ListeningSettingsView(
        availability=ListeningAvailability.READY,
        wake_sensitivity=data.wake_sensitivity,
        follow_up_seconds=data.follow_up_seconds,
        lowers_other_sounds=data.lowers_other_sounds,
        speech_threshold=data.speech_threshold,
        wake_match=data.wake_match,
        wake_readiness=data.wake_readiness,
        adapts_speech_end=data.adapts_speech_end,
        speech_end_seconds=data.speech_end_seconds,
    )


def _read_threshold(stored: Any) -> float | None:
    """저장된 값을 말소리 문턱으로 읽습니다. 고를 수 있는 범위의 수가 아니면 없는 것으로 봅니다."""
    is_number = isinstance(stored, int | float) and not isinstance(stored, bool)
    if not is_number or not SPEECH_THRESHOLD_MIN <= stored <= SPEECH_THRESHOLD_MAX:
        return None
    return float(stored)


def _read_match(stored: Any) -> WakeMatch | None:
    """저장된 값을 호출어 일치로 읽습니다. 아는 낱말이 아니면 없는 것으로 봅니다."""
    if not isinstance(stored, str):
        return None
    try:
        return WakeMatch(stored)
    except ValueError:
        return None


def _read_sensitivity(stored: Any) -> WakeSensitivity | None:
    """저장된 값을 감도로 읽습니다. 아는 낱말이 아니면 없는 것으로 봅니다."""
    if not isinstance(stored, str):
        return None
    try:
        return WakeSensitivity(stored)
    except ValueError:
        return None


def _read_follow_up(stored: Any) -> int | None:
    """저장된 값을 이어서 듣는 시간으로 읽습니다. 고를 수 있는 값이 아니면 없는 것으로 봅니다."""
    is_choice = isinstance(stored, int) and not isinstance(stored, bool)
    return stored if is_choice and stored in FOLLOW_UP_CHOICES else None


def _read_flag(stored: Any) -> bool | None:
    """저장된 값을 켜고 끄는 값으로 읽습니다. 참과 거짓이 아니면 없는 것으로 봅니다."""
    return stored if isinstance(stored, bool) else None


class ListeningSettingsService:
    """듣기 설정 서비스."""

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

    async def read(self) -> ListeningSettingsView:
        """
        듣기 설정의 지금 상태를 읽습니다.

        @returns: 호스트 에이전트가 쓰고 있는 값. 호스트 에이전트가 없거나 소리 장치 없이 돌면 그렇다고 답합니다.
        @raises ApiError: 호스트 에이전트가 읽다가 실패했을 때(502)
        """
        try:
            data = await self._control.run(
                COMMAND_LISTENING_STATUS,
                NoArguments(),
                ListeningStatusData,
                timeout_seconds=_TIMEOUT_SECONDS,
            )
        except HostUnavailableError:
            return ListeningSettingsView(availability=ListeningAvailability.HOST_OFFLINE)
        except HostCommandFailedError as error:
            if error.code is ControlErrorCode.UNSUPPORTED:
                return ListeningSettingsView(availability=ListeningAvailability.UNSUPPORTED)
            raise _api_error(error) from error
        return _view(data)

    async def update(self, body: ListeningSettingsBody) -> ListeningSettingsView:
        """
        듣기 설정에서 적은 항목만 바꿉니다. 다시 띄우지 않고 다음 소리부터 따릅니다.

        @param body: 바꿀 항목
        @returns: 바꾼 뒤의 상태
        @raises ApiError: 호스트 에이전트가 없거나(503), 소리 장치 없이 돌거나(409), 바꾸다가 실패했을 때(502)
        """
        follow_up = None if body.follow_up_seconds is None else float(body.follow_up_seconds)
        arguments = ListeningSetArguments(
            wake_sensitivity=body.wake_sensitivity,
            follow_up_seconds=follow_up,
            lowers_other_sounds=body.lowers_other_sounds,
            speech_threshold=body.speech_threshold,
            wake_match=body.wake_match,
            adapts_speech_end=body.adapts_speech_end,
        )

        # 1) 호스트 에이전트가 새 값을 쓰게 합니다.
        try:
            data = await self._control.run(
                COMMAND_LISTENING_SET,
                arguments,
                ListeningStatusData,
                timeout_seconds=_TIMEOUT_SECONDS,
            )
        except HostControlError as error:
            raise _api_error(error) from error

        # 2) 받아들인 값을 적어 둡니다. 호스트 에이전트가 다시 뜨면 이 값을 알려 줍니다.
        async with session_scope(self._session_factory) as session:
            settings = SettingsRepository(session)
            if body.wake_sensitivity is not None:
                await settings.set(SENSITIVITY_KEY, body.wake_sensitivity.value)
            # 감도를 골랐어도 숫자로 골랐어도, 호스트 에이전트가 받아들인 문턱을 적어 둡니다.
            # 다시 알릴 때는 이 숫자가 감도보다 앞섭니다.
            if body.wake_sensitivity is not None or body.speech_threshold is not None:
                await settings.set(THRESHOLD_KEY, data.speech_threshold)
            if body.wake_match is not None:
                await settings.set(MATCH_KEY, body.wake_match.value)
            if body.follow_up_seconds is not None:
                await settings.set(FOLLOW_UP_KEY, body.follow_up_seconds)
            # 다른 프로그램의 음량을 다룰 수 없는 PC는 이 항목을 받아들이지 않으므로 적지 않습니다.
            if body.lowers_other_sounds is not None and data.lowers_other_sounds is not None:
                await settings.set(OTHER_SOUNDS_KEY, body.lowers_other_sounds)
            # 이 기능을 모르는 옛 호스트 에이전트는 값을 알려 주지 않으므로 적지 않습니다.
            if body.adapts_speech_end is not None and data.adapts_speech_end is not None:
                await settings.set(SPEECH_END_KEY, body.adapts_speech_end)
        logger.info(
            "듣기 설정을 바꿨습니다 (speech_threshold=%.2f, wake_match=%s, follow_up_seconds=%s,"
            " lowers_other_sounds=%s, adapts_speech_end=%s)",
            data.speech_threshold,
            data.wake_match.value,
            data.follow_up_seconds,
            data.lowers_other_sounds,
            data.adapts_speech_end,
        )
        return _view(data)

    async def restore(self) -> None:
        """
        적어 둔 듣기 설정과 호출 연습 여부를 호스트 에이전트에 알립니다.

        첫 설정을 마치기 전이면 호출 연습을 켭니다. 호스트 에이전트가 받지 않으면(소리 장치 없이 돎) 남겨만 둡니다.
        """
        # 1) 적어 둔 값과 첫 설정을 마쳤는지를 읽습니다.
        async with session_scope(self._session_factory) as session:
            settings = SettingsRepository(session)
            stored = await settings.get_by_prefix(LISTENING_SETTING_PREFIX)
            completed_at = await settings.get(SETUP_COMPLETED_SETTING_KEY)
        sensitivity = _read_sensitivity(stored.get(SENSITIVITY_KEY))
        follow_up = _read_follow_up(stored.get(FOLLOW_UP_KEY))
        lowers_other_sounds = _read_flag(stored.get(OTHER_SOUNDS_KEY))
        threshold = _read_threshold(stored.get(THRESHOLD_KEY))
        match = _read_match(stored.get(MATCH_KEY))
        adapts_speech_end = _read_flag(stored.get(SPEECH_END_KEY))

        # 2) 호출 연습은 첫 설정을 마칠 때까지 켭니다. 마친 뒤에는 바꾼 값이 있을 때만 알립니다.
        is_wake_trial = completed_at is None
        values = (sensitivity, follow_up, lowers_other_sounds, threshold, match, adapts_speech_end)
        if not is_wake_trial and all(value is None for value in values):
            return
        arguments = ListeningSetArguments(
            wake_sensitivity=sensitivity,
            follow_up_seconds=None if follow_up is None else float(follow_up),
            lowers_other_sounds=lowers_other_sounds,
            speech_threshold=threshold,
            wake_match=match,
            wake_trial=True if is_wake_trial else None,
            adapts_speech_end=adapts_speech_end,
        )

        # 3) 호스트 에이전트에 알립니다.
        try:
            await self._control.run(
                COMMAND_LISTENING_SET,
                arguments,
                ListeningStatusData,
                timeout_seconds=_TIMEOUT_SECONDS,
            )
        except HostControlError as error:
            logger.info("적어 둔 듣기 설정을 호스트 에이전트가 받지 않았습니다: %s", error.detail)

    async def end_wake_trial(self) -> None:
        """
        첫 설정을 마쳤으니 호출 연습을 끕니다. 이제부터 호출어 뒤의 말을 명령으로 듣습니다.

        호스트 에이전트가 없거나 받지 않으면 남겨만 둡니다. 다시 붙을 때 첫 설정을 마친 것을 보고 켜지 않습니다.
        """
        try:
            await self._control.run(
                COMMAND_LISTENING_SET,
                ListeningSetArguments(wake_trial=False),
                ListeningStatusData,
                timeout_seconds=_TIMEOUT_SECONDS,
            )
        except HostControlError as error:
            logger.info(
                "호출 연습을 끄라는 말을 호스트 에이전트가 받지 않았습니다: %s", error.detail
            )

    async def aclose(self) -> None:
        """알리던 일을 그만두고 끝나기를 기다립니다."""
        tasks = list(self._restoring)
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)

    def _on_connection_change(self, is_connected: bool) -> None:
        """호스트 에이전트가 붙으면 적어 둔 듣기 설정을 알립니다."""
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
            logger.warning("적어 둔 듣기 설정을 알리지 못했습니다: %s", type(error).__name__)
