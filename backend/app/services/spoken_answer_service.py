"""
@file spoken_answer_service.py
@description service 계층(SVC-VOICE) — 글로 쓴 답을 소리 내어 들려주기 전에, 긴 답이면 모델로 한 번 더 줄입니다.
@module backend.app.services.spoken_answer_service

긴 답을 끝까지 읽으면 음성 대답이 너무 오래 걸립니다. 읽을 글자 수가 정한 길이를 넘는 답은
모델이 두 문장쯤으로 줄인 말만 들려주고, 답 전체는 화면에 그대로 둡니다. 줄인 말을 제때
받지 못하면 답의 앞 문장만 들려줍니다. 정한 길이 안의 답은 그대로 들려줍니다.
"""

import asyncio
import logging
import re
from collections.abc import Sequence
from dataclasses import dataclass

from harness.context.spoken_summary import SpokenSummarizer
from harness.parsing.sentence_splitter import split_sentences
from harness.parsing.speech_text import speakable_text
from shared.config.settings import VoiceSettings

logger = logging.getLogger(__name__)

_SPACES = re.compile(r"\s+")


@dataclass(frozen=True)
class SpokenForm:
    """
    답을 소리 내어 들려줄 모양.

    @param sentences: 말할 문장
    @param is_shortened: 글로 쓴 답보다 줄였는지(줄인 말이거나 앞 문장만). 줄였으면 답 전체는 화면에만 있습니다.
    """

    sentences: tuple[str, ...]
    is_shortened: bool


def spoken_length(text: str) -> int:
    """
    글을 소리 내어 읽을 때의 글자 수를 셉니다. 읽지 않는 것(코드, 주소, 꾸밈 기호)과 빈칸은 세지 않습니다.

    @param text: 답의 글(마크다운이 섞여 있을 수 있음)
    @returns: 읽을 글자 수
    """
    return len(_SPACES.sub("", speakable_text(text)))


class SpokenAnswerService:
    """긴 답을 말로 들려줄 짧은 모양으로 줄이는 서비스."""

    def __init__(self, *, settings: VoiceSettings) -> None:
        """
        @param settings: 음성 대화의 한도(환경변수에서 읽은 값). 줄일지와 기준 길이, 기다리는 시간을 읽습니다.
        """
        self._is_enabled = settings.summary_enabled
        self._min_characters = settings.summary_min_characters
        self._timeout_seconds = settings.summary_timeout_seconds

    @property
    def is_enabled(self) -> bool:
        """긴 답을 줄여서 말하게 되어 있는지."""
        return self._is_enabled

    async def shorten(
        self,
        sentences: Sequence[str],
        *,
        question: str,
        summarizer: SpokenSummarizer | None,
    ) -> SpokenForm:
        """
        답의 문장을 받아, 소리 내어 들려줄 모양을 정합니다. 오류를 내지 않습니다.

        @param sentences: 글로 쓴 답의 문장(나온 차례대로)
        @param question: 그 답을 부른 사용자의 말
        @param summarizer: 답을 줄이는 요약기. 없으면 긴 답은 앞 문장만 들려줍니다.
        @returns: 말할 문장과, 줄였는지
        """
        # 1) 꺼 두었거나 정한 길이 안의 답은 그대로 말합니다.
        answer = "".join(sentences)
        length = spoken_length(answer)
        if not self._is_enabled or length <= self._min_characters:
            return SpokenForm(sentences=tuple(sentences), is_shortened=False)

        # 2) 모델에게 한 번 더 줄이게 합니다. 줄인 말이 답보다 짧을 때만 씁니다.
        summary = await self._summarize(summarizer, question, answer)
        if summary is not None and spoken_length(summary) < length:
            return SpokenForm(sentences=tuple(split_sentences(summary)), is_shortened=True)

        # 3) 줄인 말을 받지 못했으면 답의 앞 문장만 말합니다.
        return SpokenForm(sentences=self._leading(sentences), is_shortened=True)

    async def _summarize(
        self, summarizer: SpokenSummarizer | None, question: str, answer: str
    ) -> str | None:
        """요약기에 답을 넘겨 줄인 말을 받습니다. 제때 받지 못했거나 실패했으면 None입니다."""
        if summarizer is None:
            return None
        try:
            async with asyncio.timeout(self._timeout_seconds):
                return await summarizer.summarize(question, answer)
        except TimeoutError:
            logger.warning("줄인 말을 제때 받지 못해 답의 앞 문장만 말합니다")
        except Exception:
            # 말하기가 멈추지 않게, 요약의 어떤 오류에도 앞 문장으로 대신합니다.
            logger.exception("답을 말로 줄이지 못했습니다")
        return None

    def _leading(self, sentences: Sequence[str]) -> tuple[str, ...]:
        """
        정한 길이 안에 드는 앞 문장을 고릅니다. 첫 문장은 길이를 넘더라도 넣습니다.

        @param sentences: 글로 쓴 답의 문장
        @returns: 말할 앞 문장
        """
        kept: list[str] = []
        total = 0
        for sentence in sentences:
            length = spoken_length(sentence)
            # 읽을 문장을 하나라도 넣은 뒤에, 길이를 넘기는 문장에서 그칩니다.
            if total > 0 and total + length > self._min_characters:
                break
            kept.append(sentence)
            total += length
        return tuple(kept)
