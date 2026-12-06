"""
@file answer_replay.py
@description service 계층(SVC-VOICE-01) — 말로 전한 가장 최근의 답을 기억해, 다시 들려주거나 끊긴 곳부터 이어 말할 문장을 정합니다(VR-13).
@module backend.app.services.answer_replay

"다시 말해 줘"에는 직전 답을 처음부터 그대로 들려주고, "계속해"에는 끼어들기나 정지로 끊긴 답을
끊긴 문장부터 이어 말합니다. 소리를 내는 일은 음성 턴 서비스가 하고, 여기서는 무엇을 말할지와
다시 말한 뒤에 기록을 어떻게 고칠지를 정합니다. 끊긴 답을 이어 말하면 대화 기록의 답도
실제로 들려준 데까지로 고쳐 적습니다(VR-19).

모델이 답을 다 만들기 전에 끊긴 답은 남은 글이 없으므로 이어 말하지 않습니다. 그때의 "계속해"는
보통의 말처럼 모델에 넘깁니다.
"""

import uuid
from collections.abc import Sequence
from dataclasses import dataclass

from backend.app.services.conversation_service import ConversationService
from backend.app.services.speech_service import ResumeSentence, SpeechOutcome
from backend.app.services.voice_phrases import AnswerCommand
from harness.parsing.sentence_splitter import split_sentences


@dataclass
class _HeardAnswer:
    """
    말로 전한 가장 최근의 답.

    @param conversation_id: 답이 속한 대화
    @param turn_index: 답이 속한 턴의 번호
    @param question: 그 답을 부른 사용자의 말
    @param text: 모델이 만든 답 전체
    @param heard_text: 대화 기록에 남은, 실제로 들려준 데까지의 글
    @param resume: 끊긴 문장부터 남은 문장. 다 들려줬으면 비어 있습니다.
    @param is_record_cut: 기록된 답이 끊긴 채인지. 이어 말하면 기록을 고쳐 적습니다.
    """

    conversation_id: uuid.UUID
    turn_index: int
    question: str
    text: str
    heard_text: str
    resume: tuple[ResumeSentence, ...]
    is_record_cut: bool


@dataclass(frozen=True)
class RestoredAnswer:
    """
    이어 말한 뒤 고쳐 적은 답. 화면이 이 턴의 기록을 다시 읽게 알릴 때 씁니다.

    @param conversation_id: 답이 속한 대화
    @param turn_index: 답이 속한 턴의 번호
    @param question: 그 답을 부른 사용자의 말
    @param text: 고쳐 적은 답의 글
    """

    conversation_id: uuid.UUID
    turn_index: int
    question: str
    text: str


class AnswerReplay:
    """말로 전한 가장 최근의 답을 다시 들려주거나 이어 말하는 일의 계획과 뒷정리."""

    def __init__(self, *, conversations: ConversationService) -> None:
        """
        @param conversations: 대화 서비스. 기록된 마지막 답을 읽고, 끊긴 답을 고쳐 적습니다.
        """
        self._conversations = conversations
        self._last: _HeardAnswer | None = None

    def remember(
        self,
        *,
        conversation_id: uuid.UUID,
        turn_index: int,
        question: str,
        text: str,
        heard_text: str,
        resume: Sequence[ResumeSentence],
    ) -> None:
        """
        말로 전한 답을 기억합니다. 답이 없던 턴은 앞선 답을 그대로 둡니다.

        @param conversation_id: 답이 속한 대화
        @param turn_index: 답이 속한 턴의 번호
        @param question: 그 답을 부른 사용자의 말
        @param text: 모델이 만든 답 전체
        @param heard_text: 실제로 들려준 데까지의 글(대화 기록에 남은 글)
        @param resume: 끊긴 문장부터 남은 문장. 다 들려줬거나, 답을 다 만들기 전에 끊겼으면 빈 값
        """
        if not text.strip():
            return
        sentences = tuple(resume)
        self._last = _HeardAnswer(
            conversation_id=conversation_id,
            turn_index=turn_index,
            question=question,
            text=text,
            heard_text=heard_text,
            resume=sentences,
            is_record_cut=bool(sentences),
        )

    async def plan(self, command: AnswerCommand) -> tuple[ResumeSentence, ...] | None:
        """
        명령에 따라 다시 말할 문장을 정합니다.

        @param command: 다시 듣기인지 이어 듣기인지
        @returns: 말할 문장. 들려줄 답이 없으면 빈 값, 여기서 다룰 말이 아니면(이어 말할 것이
            없는 "계속해") None
        """
        # 이어 듣기: 끊긴 답이 있을 때만 여기서 다룹니다.
        if command is AnswerCommand.CONTINUE:
            last = self._last
            if last is None or not last.resume:
                return None
            return last.resume

        # 다시 듣기: 직전 답을 처음부터 말합니다. 기록에 이미 있는 답이므로 다시 남기지 않습니다.
        latest = await self._latest()
        if latest is None:
            return ()
        return tuple(
            ResumeSentence(text=sentence, is_heard_before=True)
            for sentence in split_sentences(latest.text)
        )

    async def settle(self, outcome: SpeechOutcome) -> RestoredAnswer | None:
        """
        다시 말하거나 이어 말한 결과를 적습니다. 끊긴 답을 더 들려줬으면 기록을 고쳐 적습니다.

        @param outcome: 다시 말한 말하기의 결과
        @returns: 기록을 고쳐 적었으면 그 답. 고칠 것이 없었으면 None
        """
        last = self._last
        if last is None:
            return None

        # 1) 다음 "계속해"가 이어 갈 자리와, 지금까지 들려준 글을 고칩니다.
        last.resume = outcome.resume
        last.heard_text += outcome.spoken_text
        if not last.is_record_cut:
            return None
        has_heard_more = outcome.is_delivered or bool(outcome.spoken_text)
        if not has_heard_more:
            return None

        # 2) 끝까지 들려줬으면 답 전체를, 다시 끊겼으면 들려준 데까지를 기록에 적습니다.
        if outcome.is_delivered:
            last.heard_text = last.text
        was_restored = await self._conversations.restore_cut_answer(
            last.conversation_id,
            last.turn_index,
            last.heard_text,
            is_complete=outcome.is_delivered,
        )
        # 고쳐 적을 답이 사라졌으면(대화를 지웠을 때) 다음부터는 기록을 건드리지 않습니다.
        if outcome.is_delivered or not was_restored:
            last.is_record_cut = False
        if not was_restored:
            return None
        return RestoredAnswer(
            conversation_id=last.conversation_id,
            turn_index=last.turn_index,
            question=last.question,
            text=last.heard_text,
        )

    async def _latest(self) -> _HeardAnswer | None:
        """
        가장 나중에 한 답을 정합니다.

        기억해 둔 답이 지금 대화의 마지막 답이면 그것을 씁니다(끊긴 답도 전체를 압니다).
        그 뒤에 화면에서 글로 받은 답이 있거나 백엔드를 다시 띄웠으면 기록의 마지막 답을 씁니다.
        """
        conversation_id = await self._conversations.latest_or_new_conversation_id()
        recorded = await self._conversations.last_answer(conversation_id)
        last = self._last
        is_same_conversation = last is not None and last.conversation_id == conversation_id
        if last is not None and is_same_conversation:
            is_latest = recorded is None or last.turn_index >= recorded.turn_index
            if is_latest:
                return last
        if recorded is None:
            return None

        self._last = _HeardAnswer(
            conversation_id=conversation_id,
            turn_index=recorded.turn_index,
            question="",
            text=recorded.text,
            heard_text=recorded.text,
            resume=(),
            is_record_cut=False,
        )
        return self._last
