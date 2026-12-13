"""
@file test_spoken_summary.py
@description 글로 쓴 긴 답을 말로 들려줄 요약으로 줄이는 요청과, 받은 요약을 다듬는 일을 확인합니다.
@module harness.tests.test_spoken_summary
"""

from harness.context.spoken_summary import SpokenSummarizer
from harness.engines.errors import EngineUnavailableError
from harness.engines.scripted import Script, ScriptedEngine, text_script
from harness.tests.support import make_profile

_PROMPT = "답을 말로 줄입니다."
_ANSWER = "설치는 세 단계입니다.\n\n1. 파일을 받습니다.\n2. 압축을 풉니다.\n3. 실행합니다."


def _summarizer(*scripts: Script, max_answer_characters: int = 6000) -> SpokenSummarizer:
    engine = ScriptedEngine(make_profile(), scripts)
    return SpokenSummarizer(
        engine=engine,
        prompt=_PROMPT,
        max_tokens=200,
        max_answer_characters=max_answer_characters,
    )


async def test_summarizer_sends_the_question_and_the_written_answer() -> None:
    engine = ScriptedEngine(make_profile(), [text_script("파일을 받아 풀고 ", "실행하면 됩니다. ")])
    summarizer = SpokenSummarizer(
        engine=engine, prompt=_PROMPT, max_tokens=200, max_answer_characters=6000
    )

    summary = await summarizer.summarize(" 어떻게 설치해? ", _ANSWER)

    # 앞뒤 빈칸을 다듬은 요약을 돌려줍니다.
    assert summary == "파일을 받아 풀고 실행하면 됩니다."
    request = engine.requests[0]
    assert request.messages[0].plain_text == _PROMPT
    assert request.messages[1].plain_text == (
        f"## 사용자의 말\n어떻게 설치해?\n\n## 글로 쓴 답\n{_ANSWER}"
    )
    # 지어내지 않게 낮은 온도로, 짧게 만듭니다.
    assert request.generation.temperature == 0.2
    assert request.generation.max_tokens == 200


async def test_summarizer_marks_a_missing_question() -> None:
    engine = ScriptedEngine(make_profile(), [text_script("요약")])
    summarizer = SpokenSummarizer(
        engine=engine, prompt=_PROMPT, max_tokens=200, max_answer_characters=6000
    )

    await summarizer.summarize("", _ANSWER)

    assert engine.requests[0].messages[1].plain_text.startswith("## 사용자의 말\n(없음)\n\n")


async def test_summarizer_passes_only_the_head_of_a_very_long_answer() -> None:
    engine = ScriptedEngine(make_profile(), [text_script("요약")])
    summarizer = SpokenSummarizer(
        engine=engine, prompt=_PROMPT, max_tokens=200, max_answer_characters=10
    )

    await summarizer.summarize("질문", "가나다라마바사아자차카타파하")

    assert engine.requests[0].messages[1].plain_text.endswith("## 글로 쓴 답\n가나다라마바사아자차")


async def test_summarizer_returns_none_on_engine_failure_or_empty_answer() -> None:
    failing = _summarizer(EngineUnavailableError("서버 없음"))
    empty = _summarizer(text_script("   "))

    assert await failing.summarize("질문", _ANSWER) is None
    assert await empty.summarize("질문", _ANSWER) is None


async def test_summarizer_skips_the_engine_when_there_is_no_answer() -> None:
    # 대본이 없으므로, 엔진을 부르면 오류가 납니다.
    summarizer = _summarizer()

    assert await summarizer.summarize("질문", "  \n ") is None


async def test_summarizer_removes_foreign_letters_the_answer_did_not_have() -> None:
    summarizer = _summarizer(text_script("설치는 간단简单합니다."))

    assert await summarizer.summarize("질문", _ANSWER) == "설치는 간단합니다."


async def test_summarizer_keeps_foreign_letters_the_answer_had() -> None:
    summarizer = _summarizer(text_script("인사말은 こんにちは입니다."))

    summary = await summarizer.summarize("질문", "일본어 인사말은 こんにちは입니다. 낮에 씁니다.")

    assert summary == "인사말은 こんにちは입니다."
