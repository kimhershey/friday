"""
@file voice_output_service.py
@description service 계층(SVC-VOICE-02) — 프라이데이가 말하는 속도와 음량(VR-14)을 맡고, 지금 어떤 속도와 크기로 말할지 답합니다.
@module backend.app.services.voice_output_service

값은 settings 테이블에 두고, 백엔드가 뜰 때 읽어 들고 있습니다. 설정 창이나 말로 바꾸면 다음
문장부터 따릅니다. 조용한 시간에는 고른 음량에 낮추는 비율을 곱해 작게 말합니다(VR-16).
"""

import logging
from dataclasses import dataclass
from typing import Any

from sqlalchemy.exc import SQLAlchemyError

from backend.app.schemas.voice_output import (
    DEFAULT_SPEED,
    DEFAULT_VOLUME,
    SPEED_LEVELS,
    VOLUME_LEVELS,
    StyleStep,
    VoiceOutputBody,
    VoiceOutputView,
    nearest_level,
    step_level,
)
from backend.app.services.quiet_hours_service import QuietHoursService
from shared.db.engine import SessionFactory, session_scope
from shared.db.repositories.settings_repository import SettingsRepository

logger = logging.getLogger(__name__)

_PREFIX = "voice_output."
_SPEED_KEY = "voice_output.speed"
_VOLUME_KEY = "voice_output.volume"
_READS_TYPED_KEY = "voice_output.reads_typed_answers"


@dataclass(frozen=True)
class SpeechStyle:
    """
    문장 하나를 말할 방식.

    @param speed: 말하는 속도의 배수(1이 보통)
    @param gain: 만든 소리에 곱할 크기(1이 그대로)
    """

    speed: float = 1.0
    gain: float = 1.0


def _read_level(stored: Any, levels: tuple[float, ...], default: float) -> float:
    """저장된 값을 단계로 읽습니다. 숫자가 아니면 처음 값을, 단계 밖이면 가장 가까운 단계를 씁니다."""
    is_number = isinstance(stored, int | float) and not isinstance(stored, bool)
    if not is_number:
        return default
    return nearest_level(float(stored), levels)


class VoiceOutputService:
    """
    말하는 속도와 음량의 서비스.

    @param session_factory: DB 세션을 만드는 공장
    @param quiet: 조용한 시간 서비스. 지금이 조용한 시간이면 작게 말합니다.
    @param quiet_volume_ratio: 조용한 시간에 음량에 곱하는 비율(환경변수에서 읽은 값)
    """

    def __init__(
        self,
        *,
        session_factory: SessionFactory,
        quiet: QuietHoursService,
        quiet_volume_ratio: float,
    ) -> None:
        self._session_factory = session_factory
        self._quiet = quiet
        self._quiet_volume_ratio = quiet_volume_ratio
        self._speed = DEFAULT_SPEED
        self._volume = DEFAULT_VOLUME
        self._reads_typed_answers = False

    # ── 지금 말할 방식 ────────────────────────────────────────

    def style(self) -> SpeechStyle:
        """지금 문장을 말할 속도와 크기를 답합니다."""
        gain = self._volume
        if self._quiet.is_quiet:
            gain *= self._quiet_volume_ratio
        return SpeechStyle(speed=self._speed, gain=gain)

    @property
    def reads_typed_answers(self) -> bool:
        """화면에 글로 물은 질문의 답도 소리 내어 읽을지(VR-20)."""
        return self._reads_typed_answers

    # ── 읽고 바꾸기 ───────────────────────────────────────────

    def view(self) -> VoiceOutputView:
        """들고 있는 설정을 답합니다."""
        return VoiceOutputView(
            speed=self._speed,
            volume=self._volume,
            reads_typed_answers=self._reads_typed_answers,
        )

    async def load(self) -> bool:
        """
        저장된 설정을 읽어 듭니다. 백엔드가 뜰 때 한 번 부릅니다.

        DB에 닿지 못해도 백엔드는 뜹니다. 그때는 처음 값(보통 속도, 그대로의 음량)으로 돕니다.

        @returns: 읽었으면 True
        """
        try:
            await self._read()
        except (SQLAlchemyError, OSError):
            logger.warning("말하는 속도와 음량: 저장된 값을 읽지 못해 처음 값으로 돕니다")
            return False
        return True

    async def get_settings(self) -> VoiceOutputView:
        """저장된 설정을 다시 읽어 답합니다."""
        await self._read()
        return self.view()

    async def update_settings(self, body: VoiceOutputBody) -> VoiceOutputView:
        """
        말하는 방식에서 적은 항목만 바꾸고 다음 문장부터 따릅니다.

        @param body: 바꿀 항목
        @returns: 바꾼 뒤의 설정
        """
        async with session_scope(self._session_factory) as session:
            repository = SettingsRepository(session)
            if body.speed is not None:
                await repository.set(_SPEED_KEY, body.speed)
            if body.volume is not None:
                await repository.set(_VOLUME_KEY, body.volume)
            if body.reads_typed_answers is not None:
                await repository.set(_READS_TYPED_KEY, body.reads_typed_answers)

        view = await self.get_settings()
        logger.info(
            "말하는 방식을 바꿨습니다 (speed=%s, volume=%s, reads_typed_answers=%s)",
            view.speed,
            view.volume,
            view.reads_typed_answers,
        )
        return view

    async def step(
        self, *, speed: StyleStep | None = None, volume: StyleStep | None = None
    ) -> VoiceOutputView:
        """
        속도나 음량을 한 단계 옮깁니다. "천천히 말해 줘", "더 크게" 같은 말에 씁니다.

        @param speed: 속도를 옮기는 방향. 그대로 두려면 None
        @param volume: 음량을 옮기는 방향. 그대로 두려면 None
        @returns: 옮긴 뒤의 설정. 끝에 닿아 있었으면 그대로입니다.
        """
        current = await self.get_settings()
        next_speed: float | None = None
        next_volume: float | None = None
        if speed is not None:
            next_speed = step_level(current.speed, speed, SPEED_LEVELS, DEFAULT_SPEED)
        if volume is not None:
            next_volume = step_level(current.volume, volume, VOLUME_LEVELS, DEFAULT_VOLUME)
        return await self.update_settings(VoiceOutputBody(speed=next_speed, volume=next_volume))

    async def _read(self) -> None:
        """settings 테이블의 값을 읽어 듭니다. 없거나 모양이 다른 값은 처음 값으로 둡니다."""
        async with session_scope(self._session_factory) as session:
            stored = await SettingsRepository(session).get_by_prefix(_PREFIX)
        self._speed = _read_level(stored.get(_SPEED_KEY), SPEED_LEVELS, DEFAULT_SPEED)
        self._volume = _read_level(stored.get(_VOLUME_KEY), VOLUME_LEVELS, DEFAULT_VOLUME)
        self._reads_typed_answers = stored.get(_READS_TYPED_KEY) is True
