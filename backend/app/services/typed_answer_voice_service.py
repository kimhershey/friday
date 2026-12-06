"""
@file typed_answer_voice_service.py
@description service 계층(SVC-VOICE) — 화면에 글로 물은 질문의 답을, 설정을 켜 두었으면 소리 내어 읽습니다(VR-20).
@module backend.app.services.typed_answer_voice_service

글로 물은 턴의 사건은 그대로 화면으로 흘려보내고, 답의 문장이 나오는 대로 말하기에 넣습니다.
대화 기록은 화면의 답 그대로 남습니다(소리 낸 데까지만 남기는 음성 턴과 다릅니다).
듣거나 답하는 중이면 읽지 않고, 화면에서 답을 멈추면 읽기도 멈춥니다.
"""

import logging
from collections.abc import AsyncGenerator
from contextlib import aclosing

from backend.app.schemas.conversations import (
    AnswerDeltaEvent,
    AnswerRestartedEvent,
    TurnStreamEvent,
)
from backend.app.services.host_connection_service import HostConnectionService
from backend.app.services.speech_service import Speech, SpeechService
from backend.app.services.voice_output_service import VoiceOutputService
from backend.app.services.voice_session_service import VoiceSessionService
from shared.domain.voice import VoiceState

logger = logging.getLogger(__name__)

# 글로 물은 답을 읽기 시작해도 되는 음성 상태. 듣거나 답하는 중에는 끼어들지 않습니다.
_FREE_STATES = frozenset({VoiceState.IDLE, VoiceState.MUTED})


class TypedAnswerVoiceService:
    """글로 물은 답을 소리 내어 읽는 서비스."""

    def __init__(
        self,
        *,
        speech: SpeechService,
        voice: VoiceSessionService,
        host: HostConnectionService,
        output: VoiceOutputService,
    ) -> None:
        """
        @param speech: 말하기 서비스
        @param voice: 음성 세션 서비스. 듣거나 답하는 중인지 봅니다.
        @param host: 호스트 에이전트 연결. 붙어 있을 때만 읽습니다.
        @param output: 말하는 방식의 설정. 글로 물은 답도 읽을지를 여기서 읽습니다.
        """
        self._speech = speech
        self._voice = voice
        self._host = host
        self._output = output
        # 읽고 있는 답. 다음 질문의 답을 읽기 전에 멈춥니다.
        self._reading: Speech | None = None

    async def read_aloud(
        self, events: AsyncGenerator[TurnStreamEvent]
    ) -> AsyncGenerator[TurnStreamEvent]:
        """
        턴의 사건을 그대로 내주면서, 설정을 켜 두었으면 답의 문장을 소리 내어 읽습니다.

        @param events: 대화 서비스가 내는 턴의 사건
        @returns: 받은 사건 그대로
        """
        # 1) 앞선 답을 읽고 있었으면 멈추고, 이번 답을 읽을 수 있는지 턴이 시작되기 전에 봅니다.
        await self._stop_reading()
        is_reading = self._can_read()
        speech: Speech | None = None
        is_finished = False
        try:
            # 2) 사건은 화면으로 먼저 보내고, 답의 문장은 말하기에 넣습니다.
            async with aclosing(events) as stream:
                async for event in stream:
                    yield event
                    if not is_reading:
                        continue
                    if isinstance(event, AnswerDeltaEvent):
                        if speech is None:
                            speech = self._begin()
                        speech.say(event.text, is_recorded=False)
                    elif isinstance(event, AnswerRestartedEvent) and speech is not None:
                        # 모델이 답을 처음부터 다시 만듭니다. 아직 소리 내지 않은 문장은 버립니다.
                        speech.discard_unsent()
            is_finished = True
        finally:
            # 3) 답이 끝났으면 넣어 둔 문장을 끝까지 읽고, 화면에서 멈췄으면 읽기도 멈춥니다.
            if speech is not None:
                if is_finished:
                    speech.close()
                else:
                    await self._speech.stop(speech)

    def _can_read(self) -> bool:
        """지금 글로 물은 답을 읽어도 되는지 봅니다."""
        if not self._output.reads_typed_answers:
            return False
        return self._host.is_connected and self._voice.status.state in _FREE_STATES

    def _begin(self) -> Speech:
        """이번 답의 말하기를 엽니다."""
        speech = self._speech.begin()
        self._reading = speech
        return speech

    async def _stop_reading(self) -> None:
        """앞선 답을 아직 읽고 있으면 멈춥니다."""
        reading, self._reading = self._reading, None
        if reading is not None and not reading.is_ended:
            await self._speech.stop(reading)
