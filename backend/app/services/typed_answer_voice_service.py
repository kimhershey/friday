"""
@file typed_answer_voice_service.py
@description service 계층(SVC-VOICE) — 화면에 글로 물은 질문의 답을, 설정을 켜 두었으면 소리 내어 읽습니다(VR-20).
@module backend.app.services.typed_answer_voice_service

글로 물은 턴의 사건은 그대로 화면으로 흘려보내고, 답의 문장이 나오는 대로 말하기에 넣습니다.
대화 기록은 화면의 답 그대로 남습니다(소리 낸 데까지만 남기는 음성 턴과 다릅니다).
듣거나 답하는 중이면 읽지 않고, 화면에서 답을 멈추면 읽기도 멈춥니다.

긴 답을 줄여 말하게 되어 있으면 문장을 바로 읽지 않고 모아 두었다가, 답이 끝난 뒤에 긴 답이면
모델이 한 번 더 줄인 말만 읽습니다.
"""

import asyncio
import logging
from collections.abc import AsyncGenerator, Sequence
from contextlib import aclosing

from backend.app.schemas.conversations import (
    AnswerDeltaEvent,
    AnswerRestartedEvent,
    TurnStreamEvent,
)
from backend.app.services.host_connection_service import HostConnectionService
from backend.app.services.speech_service import Speech, SpeechService
from backend.app.services.spoken_answer_service import SpokenAnswerService
from backend.app.services.voice_output_service import VoiceOutputService
from backend.app.services.voice_session_service import VoiceSessionService
from harness.context.spoken_summary import SpokenSummarizer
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
        spoken_answers: SpokenAnswerService | None = None,
    ) -> None:
        """
        @param speech: 말하기 서비스
        @param voice: 음성 세션 서비스. 듣거나 답하는 중인지 봅니다.
        @param host: 호스트 에이전트 연결. 붙어 있을 때만 읽습니다.
        @param output: 말하는 방식의 설정. 글로 물은 답도 읽을지를 여기서 읽습니다.
        @param spoken_answers: 긴 답을 말로 들려줄 짧은 모양으로 줄이는 서비스. 넘기지 않으면 답의
            문장을 나오는 대로 끝까지 읽습니다.
        """
        self._speech = speech
        self._voice = voice
        self._host = host
        self._output = output
        self._spoken_answers = spoken_answers
        # 읽고 있는 답. 다음 질문의 답을 읽기 전에 멈춥니다.
        self._reading: Speech | None = None
        # 모아 둔 답을 줄여서 읽으려는 일. 다음 질문의 답을 읽기 전에 그만둡니다.
        self._preparing: asyncio.Task[None] | None = None

    async def read_aloud(
        self,
        events: AsyncGenerator[TurnStreamEvent],
        *,
        question: str = "",
        summarizer: SpokenSummarizer | None = None,
    ) -> AsyncGenerator[TurnStreamEvent]:
        """
        턴의 사건을 그대로 내주면서, 설정을 켜 두었으면 답의 문장을 소리 내어 읽습니다.

        @param events: 대화 서비스가 내는 턴의 사건
        @param question: 사용자가 글로 물은 말. 긴 답을 줄일 때 모델에 함께 넘깁니다.
        @param summarizer: 긴 답을 줄이는 요약기(답을 만든 자리의 것)
        @returns: 받은 사건 그대로
        """
        # 1) 앞선 답을 읽고 있었으면 멈추고, 이번 답을 읽을 수 있는지 턴이 시작되기 전에 봅니다.
        await self._stop_reading()
        is_reading = self._can_read()
        spoken_answers = self._spoken_answers
        is_holding = spoken_answers is not None and spoken_answers.is_enabled
        speech: Speech | None = None
        held: list[str] = []
        is_finished = False
        try:
            # 2) 사건은 화면으로 먼저 보내고, 답의 문장은 말하기에 넣거나 답이 끝날 때까지 모아 둡니다.
            async with aclosing(events) as stream:
                async for event in stream:
                    yield event
                    if not is_reading:
                        continue
                    if isinstance(event, AnswerDeltaEvent):
                        if is_holding:
                            held.append(event.text)
                            continue
                        if speech is None:
                            speech = self._begin()
                        speech.say(event.text, is_recorded=False)
                    elif isinstance(event, AnswerRestartedEvent):
                        # 모델이 답을 처음부터 다시 만듭니다. 아직 소리 내지 않은 문장은 버립니다.
                        held.clear()
                        if speech is not None:
                            speech.discard_unsent()
            is_finished = True
        finally:
            # 3) 답이 끝났으면 넣어 둔 문장을 끝까지 읽고, 화면에서 멈췄으면 읽기도 멈춥니다.
            if speech is not None:
                if is_finished:
                    speech.close()
                else:
                    await self._speech.stop(speech)
            # 4) 모아 둔 답은 화면으로 가는 사건을 붙잡지 않게 따로 줄여서 읽습니다.
            if is_finished and held and spoken_answers is not None:
                reading = self._read_held(spoken_answers, held, question, summarizer)
                self._preparing = asyncio.create_task(reading)

    async def _read_held(
        self,
        spoken_answers: SpokenAnswerService,
        sentences: Sequence[str],
        question: str,
        summarizer: SpokenSummarizer | None,
    ) -> None:
        """
        모아 둔 답을 읽습니다. 긴 답이면 모델이 한 번 더 줄인 말만 읽습니다.

        @param spoken_answers: 들려줄 모양을 정하는 서비스
        @param sentences: 글로 쓴 답의 문장
        @param question: 사용자가 글로 물은 말
        @param summarizer: 긴 답을 줄이는 요약기
        """
        try:
            form = await spoken_answers.shorten(sentences, question=question, summarizer=summarizer)
            # 줄이는 사이에 음성 대화가 시작됐거나 설정을 껐으면 읽지 않습니다.
            if not self._can_read():
                return
            speech = self._begin()
            for sentence in form.sentences:
                speech.say(sentence, is_recorded=False)
            speech.close()
        except Exception:
            logger.exception("글로 물은 답을 읽지 못했습니다")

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
        """앞선 답을 아직 읽고 있거나 읽으려고 줄이는 중이면 멈춥니다."""
        preparing, self._preparing = self._preparing, None
        if preparing is not None and not preparing.done():
            preparing.cancel()
        reading, self._reading = self._reading, None
        if reading is not None and not reading.is_ended:
            await self._speech.stop(reading)
