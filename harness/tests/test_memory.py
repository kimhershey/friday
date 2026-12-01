"""
@file test_memory.py
@description 대화에서 사실을 뽑는 추출기와, 기억한 사실을 예산에 맞춰 글로 만드는 셈을 확인합니다.
@module harness.tests.test_memory
"""

import pytest

from harness.context.memory import FactExtractor, format_facts, parse_facts
from harness.context.tokens import HeuristicTokenCounter
from harness.engines.errors import EngineTimeoutError
from harness.engines.scripted import ScriptedEngine, text_script
from harness.messages import Role
from harness.tests.support import make_profile

_PROMPT = "사실을 뽑습니다."


def _extractor(engine: ScriptedEngine) -> FactExtractor:
    return FactExtractor(
        engine=engine, prompt=_PROMPT, max_facts=3, max_characters=20, max_tokens=512
    )


@pytest.mark.parametrize(
    ("content", "expected"),
    [
        (
            '["결론부터 듣기를 좋아한다", "이름은 태훈"]',
            ["결론부터 듣기를 좋아한다", "이름은 태훈"],
        ),
        ('다음과 같습니다.\n```json\n["이름은 태훈"]\n```', ["이름은 태훈"]),
        ("- 이름은 태훈\n2) 고양이를 키운다\n", ["이름은 태훈", "고양이를 키운다"]),
        ("[]", []),
        ("없음", []),
        ("기억할 것이 없습니다.", []),
        ("사실은 다음과 같습니다.\n- 이름은 태훈", ["이름은 태훈"]),
        ("", []),
    ],
)
def test_facts_are_read_from_json_or_lines(content: str, expected: list[str]) -> None:
    assert parse_facts(content, max_facts=10, max_characters=200) == expected


def test_facts_are_deduplicated_trimmed_and_capped() -> None:
    content = (
        '["Chrome을 쓴다", "chrome을 쓴다", "\'따옴표\'", "' + "가" * 50 + '", "넷째", "다섯째"]'
    )

    facts = parse_facts(content, max_facts=4, max_characters=10)

    assert facts == ["Chrome을 쓴다", "따옴표", "가" * 10, "넷째"]


async def test_extractor_sends_the_exchange_and_returns_facts() -> None:
    engine = ScriptedEngine(make_profile(), [text_script('["평일에는 ', '7시에 일어난다"]')])

    facts = await _extractor(engine).extract("  평일엔 7시에 일어나  ", "네, 기억해 둘게요.")

    assert facts == ["평일에는 7시에 일어난다"]
    request = engine.requests[0]
    assert [message.role for message in request.messages] == [Role.SYSTEM, Role.USER]
    assert request.messages[0].text == _PROMPT
    assert request.messages[1].text == "사용자: 평일엔 7시에 일어나\n프라이데이: 네, 기억해 둘게요."
    assert request.generation.temperature == 0.0
    assert request.generation.max_tokens == 512


async def test_extractor_returns_nothing_without_user_words_or_on_engine_failure() -> None:
    silent = ScriptedEngine(make_profile(), [])
    failing = ScriptedEngine(make_profile(), [EngineTimeoutError("시간 초과")])

    assert await _extractor(silent).extract("   ", "답") == []
    assert silent.requests == []
    assert await _extractor(failing).extract("안녕") == []


def test_facts_are_formatted_newest_first_within_budget() -> None:
    counter = HeuristicTokenCounter()
    facts = ["가장 새 기억", "아주 긴 기억 " * 200, "오래된 기억"]

    text = format_facts(facts, counter=counter, max_tokens=50)

    # 예산을 넘는 긴 기억은 건너뛰고, 그 뒤의 짧은 기억은 담습니다.
    assert text == "- 가장 새 기억\n- 오래된 기억"


def test_no_facts_means_no_text() -> None:
    assert format_facts([], counter=HeuristicTokenCounter(), max_tokens=100) is None
    assert format_facts(["기억"], counter=HeuristicTokenCounter(), max_tokens=0) is None
