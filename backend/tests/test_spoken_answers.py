"""
@file test_spoken_answers.py
@description 긴 답을 말로 들려줄 짧은 모양으로 줄이는 규칙을 확인합니다: 기준 길이, 줄인 말, 줄이지 못했을 때의 앞 문장.
@module backend.tests.test_spoken_answers
"""

import asyncio
from collections.abc import AsyncGenerator

from backend.app.services.spoken_answer_service import (
    SpokenAnswerService,
    SpokenForm,
    spoken_length,
)
from harness.context.spoken_summary import SpokenSummarizer
from harness.engines.errors import EngineUnavailableError
from harness.engines.ports import ChatRequest, EngineEvent
from harness.engines.scripted import Script, ScriptedEngine, text_script
from harness.tests.support import make_profile
from shared.config.settings import VoiceSettings

# 문장 하나가 빈칸 빼고 20자입니다.
_SENTENCE = "가나다라마 바사아자차 카타파하가 나다라마. "
_SHORT = (_SENTENCE,) * 5
_LONG = (_SENTENCE,) * 6


def _service(**changes: object) -> SpokenAnswerService:
    settings = VoiceSettings.model_validate({"summary_min_characters": 100, **changes})
    return SpokenAnswerService(settings=settings)


def _summarizer(*scripts: Script) -> tuple[SpokenSummarizer, ScriptedEngine]:
    engine = ScriptedEngine(make_profile(), scripts)
    summarizer = SpokenSummarizer(
        engine=engine, prompt="줄입니다.", max_tokens=200, max_answer_characters=6000
    )
    return summarizer, engine


def test_spoken_length_counts_only_what_is_read_aloud() -> None:
    assert spoken_length(_SENTENCE) == 20
    # 꾸밈 기호, 주소, 코드 블록, 빈칸은 세지 않습니다.
    assert spoken_length("**가나** 다라\n\n```\nprint(1)\n```\nhttps://example.com 마") == 5


async def test_answer_within_the_limit_is_spoken_as_written() -> None:
    summarizer, engine = _summarizer()

    form = await _service().shorten(_SHORT, question="질문", summarizer=summarizer)

    # 꼭 100자인 답은 줄이지 않고, 모델도 부르지 않습니다.
    assert form == SpokenForm(sentences=_SHORT, is_shortened=False)
    assert engine.requests == []


async def test_answer_over_the_limit_is_summarized_by_the_model() -> None:
    summarizer, engine = _summarizer(text_script("첫째 요약입니다. 둘째 요약입니다."))

    form = await _service().shorten(_LONG, question="질문", summarizer=summarizer)

    assert form == SpokenForm(sentences=("첫째 요약입니다.", "둘째 요약입니다."), is_shortened=True)
    assert "".join(_LONG).strip() in engine.requests[0].messages[1].plain_text


async def test_code_and_addresses_do_not_make_an_answer_long() -> None:
    summarizer, engine = _summarizer()
    sentences = ("이렇게 쓰면 됩니다.\n", "```python\n" + "print('x')\n" * 40 + "```\n")

    form = await _service().shorten(sentences, question="질문", summarizer=summarizer)

    assert not form.is_shortened
    assert engine.requests == []


async def test_long_answer_is_spoken_as_written_when_summaries_are_turned_off() -> None:
    summarizer, engine = _summarizer()
    service = _service(summary_enabled=False)

    form = await service.shorten(_LONG, question="질문", summarizer=summarizer)

    assert not service.is_enabled
    assert form == SpokenForm(sentences=_LONG, is_shortened=False)
    assert engine.requests == []


async def test_leading_sentences_are_spoken_when_the_model_fails() -> None:
    summarizer, _engine = _summarizer(EngineUnavailableError("서버 없음"))

    form = await _service().shorten(_LONG, question="질문", summarizer=summarizer)

    # 기준 길이 안에 드는 앞의 다섯 문장만 말합니다.
    assert form == SpokenForm(sentences=_SHORT, is_shortened=True)


async def test_leading_sentences_are_spoken_without_a_summarizer() -> None:
    form = await _service().shorten(_LONG, question="질문", summarizer=None)

    assert form == SpokenForm(sentences=_SHORT, is_shortened=True)


async def test_first_sentence_is_spoken_even_when_it_alone_is_over_the_limit() -> None:
    code = "```\nprint(1)\n```\n"
    long_sentence = "가" * 150 + ". "

    form = await _service().shorten(
        (code, long_sentence, _SENTENCE), question="질문", summarizer=None
    )

    # 읽을 것이 없는 코드는 길이에 들지 않고, 읽을 첫 문장은 길어도 넣습니다.
    assert form == SpokenForm(sentences=(code, long_sentence), is_shortened=True)


async def test_summary_that_is_not_shorter_is_not_used() -> None:
    summarizer, _engine = _summarizer(text_script("".join(_LONG) + _SENTENCE))

    form = await _service().shorten(_LONG, question="질문", summarizer=summarizer)

    assert form == SpokenForm(sentences=_SHORT, is_shortened=True)


async def test_leading_sentences_are_spoken_when_the_summary_is_late() -> None:
    class _SlowEngine(ScriptedEngine):
        async def stream_chat(self, request: ChatRequest) -> AsyncGenerator[EngineEvent]:
            await asyncio.sleep(10)
            for event in text_script("늦은 요약입니다."):
                yield event

    summarizer = SpokenSummarizer(
        engine=_SlowEngine(make_profile(), []),
        prompt="줄입니다.",
        max_tokens=200,
        max_answer_characters=6000,
    )
    service = _service(summary_timeout_seconds=0.05)

    form = await service.shorten(_LONG, question="질문", summarizer=summarizer)

    assert form == SpokenForm(sentences=_SHORT, is_shortened=True)


async def test_unexpected_summary_error_falls_back_to_leading_sentences() -> None:
    summarizer, _engine = _summarizer(RuntimeError("뜻밖의 오류"))

    form = await _service().shorten(_LONG, question="질문", summarizer=summarizer)

    assert form == SpokenForm(sentences=_SHORT, is_shortened=True)
