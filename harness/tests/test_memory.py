"""
@file test_memory.py
@description 대화에서 사실을 뽑는 추출기와, 기억한 사실을 예산에 맞춰 글로 만드는 셈을 확인합니다.
@module harness.tests.test_memory
"""

import json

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


def test_what_the_user_asked_this_time_is_not_a_fact() -> None:
    content = json.dumps(
        [
            "사용자는 회의 알림 설정을 요청했다",
            "치과 알림을 삭제해 달라는 요청을 했다",
            "사용자는 자신의 컴퓨터 상태에 대해 문의했습니다.",
            "사용자가 AI의 이름을 물어보았다",
            "사용자는 메모장에 '오늘 할 일'을 작성하도록 지시했다",
            "사용자는 PC에서 작동하는 개인 비서와 상호작용하고 있다.",
            "사용자는 답을 짧게 해 달라고 늘 요청한다",
            "사용자의 생일은 3월 5일이다",
        ],
        ensure_ascii=False,
    )

    # 이번에 시키거나 물은 일은 버리고, 늘 그런 선호와 사실만 남깁니다.
    assert parse_facts(content, max_facts=10, max_characters=200) == [
        "사용자는 답을 짧게 해 달라고 늘 요청한다",
        "사용자의 생일은 3월 5일이다",
    ]


def test_what_is_true_only_today_is_not_a_fact() -> None:
    content = json.dumps(
        [
            "사용자는 오늘 기분이 우울하다고 표현했다",
            "모레 오후 3시에 치과 관련 알림을 설정해야 한다",
            "사용자는 방금 계산기를 켰다",
            "기억할 만한 이전 대화 내용이 없습니다",
            "사용자는 평일에는 7시에 일어난다",
            "사용자는 내일로 미루는 습관이 싫다",
        ],
        ensure_ascii=False,
    )

    assert parse_facts(content, max_facts=10, max_characters=200) == [
        "사용자는 평일에는 7시에 일어난다",
        "사용자는 내일로 미루는 습관이 싫다",
    ]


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
    assert await _extractor(failing).extract("나는 고양이를 키워") == []
    assert len(failing.requests) == 1


@pytest.mark.parametrize(
    "text",
    [
        "롤 켜줘",
        "카톡에서 생일인 친구 목록 접어줘",
        "내 메일 확인해 주세요",
        "지금 PC 상태 어때?",
        "내 생일이 언제였지?",
        "최소아",
        "프라이데이 최소화",
        "메모장 창 최소화해",
    ],
)
async def test_orders_questions_and_lone_words_are_not_sent_to_the_extractor(text: str) -> None:
    engine = ScriptedEngine(make_profile(), [text_script('["사용자는 롤을 하고 싶어 한다"]')])

    # 시킨 일, 물음, 잘못 알아들은 낱말에서 뽑은 글은 사용자에 대한 사실이 아닙니다.
    assert await _extractor(engine).extract(text, "알겠습니다.") == []
    assert engine.requests == []


@pytest.mark.parametrize(
    "text",
    [
        "평일엔 7시에 일어나",
        "나 고양이 키워",
        "커피 좋아해",
        "제 이름은 홍길동입니다",
        "앞으로 대답은 짧게 해줘",
        "내가 제일 좋아하는 음식은 김치찌개야. 기억해줘",
    ],
)
async def test_what_the_user_tells_about_themselves_is_sent_to_the_extractor(text: str) -> None:
    engine = ScriptedEngine(make_profile(), [text_script('["사실"]')])

    assert await _extractor(engine).extract(text) == ["사실"]
    assert len(engine.requests) == 1


def test_a_fact_that_differs_only_by_a_full_stop_is_one_fact() -> None:
    content = '["롤을 즐겨 한다.", "롤을 즐겨 한다"]'

    assert parse_facts(content, max_facts=10, max_characters=200) == ["롤을 즐겨 한다"]


def test_facts_are_formatted_newest_first_within_budget() -> None:
    counter = HeuristicTokenCounter()
    facts = ["가장 새 기억", "아주 긴 기억 " * 200, "오래된 기억"]

    text = format_facts(facts, counter=counter, max_tokens=50)

    # 예산을 넘는 긴 기억은 건너뛰고, 그 뒤의 짧은 기억은 담습니다.
    assert text == "- 가장 새 기억\n- 오래된 기억"


def test_no_facts_means_no_text() -> None:
    assert format_facts([], counter=HeuristicTokenCounter(), max_tokens=100) is None
    assert format_facts(["기억"], counter=HeuristicTokenCounter(), max_tokens=0) is None
