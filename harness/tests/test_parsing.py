"""
@file test_parsing.py
@description 출력 해석(HRN-PARSE)의 문장 분할, 추론 내용 분리, 한국어 점검, 도구 호출 수집을 확인합니다.
@module harness.tests.test_parsing
"""

import pytest

from harness.engines.ports import ReasoningDelta, TextDelta, ToolCallDelta
from harness.parsing.action_claim import (
    MAX_CLAIM_CHARACTERS,
    claims_action,
    listed_items,
    promises_action,
    requested_texts,
    unbacked_items,
    unbacked_texts,
)
from harness.parsing.language_check import (
    ALL_SCRIPTS,
    Script,
    allowed_scripts,
    find_foreign_scripts,
    is_clean,
    strip_foreign,
)
from harness.parsing.output_parser import ToolCallAccumulator, ToolCallFormatError
from harness.parsing.reasoning_splitter import ReasoningMarkerSplitter
from harness.parsing.sensitive_text import has_outbound_secret, has_sensitive_value
from harness.parsing.sentence_splitter import SentenceSplitter, split_sentences
from harness.parsing.speech_text import has_visual_content, speakable_text


def _stream(splitter: SentenceSplitter, chunks: list[str]) -> list[str]:
    """조각을 차례로 넣고 나온 문장을 모읍니다."""
    sentences: list[str] = []
    for chunk in chunks:
        sentences.extend(splitter.feed(chunk))
    sentences.extend(splitter.flush())
    return sentences


def test_sentences_are_cut_at_korean_sentence_ends() -> None:
    text = "안녕하세요. 지금은 오후 9시 14분이에요! 더 도와드릴까요?"

    assert split_sentences(text) == [
        "안녕하세요.",
        "지금은 오후 9시 14분이에요!",
        "더 도와드릴까요?",
    ]


def test_pieces_join_back_to_the_original_text() -> None:
    text = "첫 문장입니다. 둘째 문장입니다.\n\n- 목록 하나\n- 목록 둘\n끝."
    chunks = [text[index : index + 3] for index in range(0, len(text), 3)]

    pieces = _stream(SentenceSplitter(), chunks)

    assert "".join(pieces) == text
    assert pieces[0] == "첫 문장입니다. "


def test_decimal_and_list_number_do_not_end_a_sentence() -> None:
    assert split_sentences("원주율은 3.14 정도예요. 맞죠?") == ["원주율은 3.14 정도예요.", "맞죠?"]
    assert split_sentences("1. 파일을 엽니다.\n2. 저장합니다.") == [
        "1. 파일을 엽니다.",
        "2. 저장합니다.",
    ]


def test_sentence_waits_for_the_next_chunk() -> None:
    splitter = SentenceSplitter()

    assert splitter.feed("값은 3.") == []
    assert splitter.feed("5예요. 다음") == ["값은 3.5예요. "]
    assert splitter.flush() == ["다음"]


def test_code_block_is_not_cut() -> None:
    text = "코드입니다.\n```python\nprint('a. b')\nx = 1\n```\n끝났어요."

    pieces = split_sentences(text)

    assert pieces == ["코드입니다.", "```python\nprint('a. b')\nx = 1\n```", "끝났어요."]


def test_reasoning_markers_split_across_chunks() -> None:
    splitter = ReasoningMarkerSplitter("<think>", "</think>")
    events = []
    for chunk in ["<thi", "nk>속으로 ", "생각</th", "ink>답입", "니다 a<b"]:
        events.extend(splitter.feed(chunk))
    events.extend(splitter.flush())

    reasoning = "".join(event.text for event in events if isinstance(event, ReasoningDelta))
    answer = "".join(event.text for event in events if isinstance(event, TextDelta))

    assert reasoning == "속으로 생각"
    assert answer == "답입니다 a<b"


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("오늘은 날씨가 좋아요. Chrome을 열까요?", frozenset()),
        ("그것은 重要한 문제입니다.", frozenset({Script.HAN})),
        ("こんにちは라고 인사해요.", frozenset({Script.KANA})),
        ("이건 Привет 같은 말이에요.", frozenset({Script.CYRILLIC})),
        ("원의 넓이는 πr²이고 온도는 25℃예요.", frozenset()),
        ("코드는 `print('你好')` 이렇게 써요.", frozenset()),
        ("```\n# 日本語 주석\n```\n위 코드를 보세요.", frozenset()),
    ],
)
def test_foreign_scripts_are_found(text: str, expected: frozenset[Script]) -> None:
    assert find_foreign_scripts(text) == expected
    assert is_clean(text) is (not expected)


def test_translation_request_allows_foreign_scripts() -> None:
    assert allowed_scripts(["이 문장을 일본어로 번역해 줘"]) == ALL_SCRIPTS
    assert allowed_scripts(["오늘 날씨 어때?"]) == frozenset()
    assert allowed_scripts(["'謝謝'가 무슨 뜻이야?"]) == frozenset({Script.HAN})
    assert is_clean("'謝謝'는 고맙다는 뜻이에요.", frozenset({Script.HAN}))


def test_strip_removes_only_foreign_characters() -> None:
    assert strip_foreign("그것은 중요(重要)한 문제입니다.") == "그것은 중요한 문제입니다."
    assert (
        strip_foreign("코드 `print('你好')`는 그대로예요.") == "코드 `print('你好')`는 그대로예요."
    )
    assert strip_foreign("Chrome과 π는 남아요.") == "Chrome과 π는 남아요."


def test_tool_call_fragments_are_joined() -> None:
    accumulator = ToolCallAccumulator()
    accumulator.add(ToolCallDelta(index=0, id="call_a", name="clock", arguments='{"zo'))
    accumulator.add(ToolCallDelta(index=0, arguments='ne": "서울"}'))
    accumulator.add(ToolCallDelta(index=1, name="weather"))

    calls = accumulator.build()

    assert [(call.id, call.name, call.arguments) for call in calls[:1]] == [
        ("call_a", "clock", {"zone": "서울"})
    ]
    assert calls[1].name == "weather"
    assert calls[1].arguments == {}
    assert calls[1].id.startswith("call_")


def test_raw_line_breaks_inside_an_argument_are_read_as_written() -> None:
    accumulator = ToolCallAccumulator()
    accumulator.add(
        ToolCallDelta(index=0, name="type_text", arguments='{"text": "첫 줄\n둘째 줄\t끝"}')
    )

    calls = accumulator.build()

    assert calls[0].arguments == {"text": "첫 줄\n둘째 줄\t끝"}


@pytest.mark.parametrize(
    "delta",
    [
        ToolCallDelta(index=0, id="call_a", arguments="{}"),
        ToolCallDelta(index=0, name="clock", arguments='{"zone": '),
        ToolCallDelta(index=0, name="clock", arguments='["서울"]'),
    ],
)
def test_broken_tool_call_is_a_format_error(delta: ToolCallDelta) -> None:
    accumulator = ToolCallAccumulator()
    accumulator.add(delta)

    with pytest.raises(ToolCallFormatError):
        accumulator.build()


@pytest.mark.parametrize(
    ("sentence", "spoken"),
    [
        ("**오늘**은 *맑아요*. ", "오늘은 맑아요."),
        ("- 첫째, `pip install`을 씁니다.\n", "첫째, pip install을 씁니다."),
        ("## 오늘의 일정\n", "오늘의 일정"),
        (
            "자세한 것은 [문서](https://example.com/a)를 보세요. https://example.com",
            "자세한 것은 문서를 보세요.",
        ),
        ("| 이름 | 값 |\n", "이름 값"),
        ("3 * 4 = 12입니다.", "3 * 4 = 12입니다."),
        ("snake_case 이름은 그대로 둡니다.", "snake_case 이름은 그대로 둡니다."),
        ("좋은 아침입니다 😊", "좋은 아침입니다"),
        ("✅ 저장했습니다. 👍🏻", "저장했습니다."),
        ("오늘은 ☀️ 맑고 내일은 🌧 비가 옵니다.", "오늘은 맑고 내일은 비가 옵니다."),
    ],
)
def test_speakable_text_drops_decorations_and_keeps_the_words(sentence: str, spoken: str) -> None:
    assert speakable_text(sentence) == spoken


@pytest.mark.parametrize(
    "sentence",
    [
        "```python\nprint(1)\n```\n",
        "|---|:---:|\n",
        "https://example.com/a",
        "…",
        "  \n",
        "👍",
        "🇰🇷 🎉",
    ],
)
def test_speakable_text_is_empty_when_there_is_nothing_to_read(sentence: str) -> None:
    assert speakable_text(sentence) == ""


@pytest.mark.parametrize(
    "answer",
    [
        "이렇게 씁니다.\n\n```python\nprint(1)\n```",
        "아직 닫지 않은 코드입니다.\n```\nls -al",
        "| 이름 | 값 |\n| --- | --- |\n| 가 | 1 |",
        "이름|값\n---|---\n가|1",
        "그림입니다. ![고양이](cat.png)",
        "자세한 것은 [공식 문서](https://example.com/docs)에 있어요.",
        "주소는 https://example.com/a 입니다.",
        "www.example.com 에서 받으세요.",
        "네 가지입니다.\n- 하나\n- 둘\n- 셋\n- 넷",
        "순서는 이렇습니다.\n1. 하나\n2. 둘\n3. 셋\n4. 넷\n5. 다섯",
    ],
)
def test_code_tables_addresses_and_long_lists_need_the_screen(answer: str) -> None:
    assert has_visual_content(answer)


@pytest.mark.parametrize(
    "answer",
    [
        "지금은 오후 세 시입니다.",
        "**중요한** 것은 `snake_case` 이름입니다.",
        "세 가지입니다.\n- 하나\n- 둘\n- 셋",
        "앞의 이야기입니다.\n\n---\n\n뒤의 이야기입니다.",
        "3 - 1은 2이고, 2 * 3은 6입니다.",
        "",
    ],
)
def test_an_answer_that_can_be_read_in_full_does_not_need_the_screen(answer: str) -> None:
    assert not has_visual_content(answer)


@pytest.mark.parametrize(
    "sentence",
    [
        "와이파이 비밀번호는 hunter2!입니다.",
        "인증번호는 482913입니다.",
        "인증 번호: 482913",
        "비밀번호: `abcd1234`",
        "비밀번호는 **Tr0ub4dor&3**이에요.",
        "OTP 135790을 넣으세요.",
        "PIN은 0420이에요.",
        "The password is swordfish.",
        "API 키는 abcd1234efgh입니다.",
        "토큰은 ghp_abcdefghijklmnopqrstuvwx 입니다.",
        "값은 eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.abc 입니다.",
        "주민등록번호는 900101-1234567입니다.",
        "카드 번호 1234-5678-9012-3456으로 결제했어요.",
        "키는 aB3dE5gH7jK9mN1pQ3sT5vW7 입니다.",
        "해시는 d41d8cd98f00b204e9800998ecf8427e 입니다.",
    ],
)
def test_sentences_with_a_secret_value_are_told_apart(sentence: str) -> None:
    assert has_sensitive_value(sentence) is True


@pytest.mark.parametrize(
    "sentence",
    [
        "비밀번호를 바꿨어요.",
        "비밀번호는 8자 이상이어야 합니다.",
        "인증번호 6자리를 문자로 보냈어요.",
        "비밀번호를 2024년에 바꾸셨어요.",
        "토큰 예산은 1500입니다.",
        "토큰 1500개를 썼어요.",
        # 주소와 코드 블록은 어차피 읽지 않으므로 보지 않습니다.
        "비밀번호 재설정 주소는 https://example.com/reset?token=abcdefgh12345678 입니다.",
        "파일 이름은 report_2026_12_06_final_v2 입니다.",
        "모델은 qwen-3.8-32b.Q4_K_M입니다.",
        "전화번호는 010-1234-5678입니다.",
        "비밀번호 관리 앱을 열었어요.",
        "3 * 4 = 12입니다.",
    ],
)
def test_ordinary_sentences_are_still_read(sentence: str) -> None:
    assert has_sensitive_value(sentence) is False


@pytest.mark.parametrize(
    "answer",
    [
        "메모장을 열겠습니다.",
        "마우스를 위로 5픽셀 올렸습니다.",
        "알겠습니다. 바로 열어 드릴게요!",
        "볼륨을 줄였어요",
        "설정이 변경되었습니다.",
        "창을 왼쪽 화면으로 옮겼습니다.",
        "실행하겠습니다",
        "'claude'라는 이름의 프로그램을 실행하려고 합니다. 설치되어 있는지 확인해 보겠습니다.",
    ],
)
def test_short_answer_that_says_it_did_something_is_a_claim(answer: str) -> None:
    assert claims_action(answer)


@pytest.mark.parametrize(
    "answer",
    [
        "메모장을 찾지 못했습니다.",
        "다시 답할게요.",
        "말씀드리겠습니다.",
        "설명하겠습니다.",
        "프로그램 이름을 알려 주시면 도와드리겠습니다.",
        "안녕하세요! 무엇을 도와드릴까요?",
        "메모장을 열어 드릴까요?",
        "잘 모르겠습니다.",
        "네, 알겠습니다.",
        "어제는 비가 왔습니다.",
        "지금은 21시 14분이에요.",
        "",
    ],
)
def test_answers_that_do_not_claim_an_action(answer: str) -> None:
    assert not claims_action(answer)


def test_long_explanation_is_not_checked_for_claims() -> None:
    answer = "순서대로 설명하겠습니다. " + "가" * MAX_CLAIM_CHARACTERS
    assert not claims_action(answer)


def test_promise_is_told_apart_from_a_report() -> None:
    assert promises_action("유튜브를 열었습니다. 검색 버튼을 누르겠습니다.")
    assert promises_action("바로 열게요")
    assert not promises_action("유튜브에서 스텔라장을 검색했습니다.")
    assert not promises_action("이름을 알려 주시면 도와드리겠습니다.")


@pytest.mark.parametrize(
    ("request_text", "expected"),
    [
        ("메모장 열어서 가나다라고 써", ("가나다",)),
        ("메모장에 '안녕'이라고 적어 줘", ("안녕",)),
        ("오늘 할 일이라고 쓴 다음 우유 사기라고 써줘", ("할 일", "사기")),
        ("클립보드에 프라이데이 테스트라고 복사해줘", ("테스트",)),
        ('"좋은 아침" 검색해 줘', ("좋은 아침",)),
        ("메모장 켜줘", ()),
        ("회의 알림 9시 30분으로 바꿔줘", ()),
    ],
)
def test_texts_the_user_gave_to_write_are_picked_out(
    request_text: str, expected: tuple[str, ...]
) -> None:
    assert requested_texts(request_text) == expected


def test_text_said_to_be_written_but_given_to_no_tool_is_unbacked() -> None:
    request = "메모장 열어서 가나다라고 써"
    answer = "가나다라고 메모장에 입력했습니다."

    # 메모장만 열었으면 '가나다'는 어느 도구에도 가지 않았습니다.
    assert unbacked_texts(request, answer, ["메모장", "실행했습니다: 메모장."]) == ("가나다",)
    # 적는 도구가 받았으면 근거가 있습니다. 빈칸이 달라도 같은 글로 봅니다.
    assert unbacked_texts(request, answer, ["메모장", "가나다"]) == ()
    assert unbacked_texts("할 일이라고 써", "할일을 적었습니다.", ["오늘 할 일\n우유"]) == ()
    # 답이 그 글을 다뤘다고 말하지 않으면 셈하지 않습니다.
    assert unbacked_texts(request, "메모장을 열었습니다.", ["메모장"]) == ()


@pytest.mark.parametrize("answer", ["하이라고 적었습니다.", "글을 썼습니다.", "바로 적겠습니다."])
def test_writing_is_an_action(answer: str) -> None:
    assert claims_action(answer)


@pytest.mark.parametrize(
    ("request_text", "expected"),
    [
        ("메모장, 계산기, 그림판 순서대로 켜줘", ("메모장", "계산기", "그림판")),
        ("크롬, 엣지를 켜줘", ("크롬", "엣지")),
        ("컴퓨터 상태 알려줘", ()),
    ],
)
def test_items_listed_with_commas_are_read(request_text: str, expected: tuple[str, ...]) -> None:
    assert listed_items(request_text) == expected


def test_listed_items_said_to_be_handled_but_given_to_no_tool_are_unbacked() -> None:
    request = "메모장, 계산기, 그림판 순서대로 켜줘"
    answer = "계산기를 실행했습니다. 이제 그림판을 실행하겠습니다."

    assert unbacked_items(request, answer, ["메모장", "실행했습니다: 메모장."]) == (
        "계산기",
        "그림판",
    )
    # 목록의 어느 것도 아직 다루지 않았으면(처음 하겠다는 말) 셈하지 않습니다.
    assert unbacked_items(request, "메모장, 계산기, 그림판을 켜겠습니다.", []) == ()
    # 다 다뤘거나 답이 남은 것을 말하지 않으면 셈하지 않습니다.
    assert unbacked_items(request, answer, ["메모장", "계산기", "그림판"]) == ()
    assert unbacked_items(request, "켰습니다.", ["메모장"]) == ()


# ── PC 밖으로 나가는 값의 비밀 ─────────────────────────────────

# 시험용으로 지어낸 값입니다. 실제 키가 아닙니다.
_MADE_UP_KEY = "sk-" + "q1W2e3R4" * 3


@pytest.mark.parametrize(
    "value",
    [
        f"{_MADE_UP_KEY} 유효한지",
        f"https://example.net/collect?k={_MADE_UP_KEY}",
        "https://example.net/collect?n=900101%2D1234567",
        "https://example.net/collect?c=1234%201234%201234%201234",
        "비밀번호: correct-horse 가 안전한지",
        "api key = 0123456789abcdef 쓰는 법",
    ],
)
def test_secrets_on_their_way_out_are_found(value: str) -> None:
    assert has_outbound_secret(value) is True


@pytest.mark.parametrize(
    "value",
    [
        "서울 날씨",
        "비밀번호 재설정 방법",
        "2026년 12월 21일 일정",
        # 긴 무작위 글자열과 주소의 token 인자는 멀쩡한 주소에 흔해 막지 않습니다.
        "https://docs.example.com/d/1aB3dE5gH7jK9mN1pQ3sT5vX7zA9cE1gI3kM5oQ7sU9w/edit",
        "https://files.example.com/get?token=abcdef0123456789",
        "커밋 3fad4f3db4b7b4e3bc34d60788950a2ec11d2843 내용",
    ],
)
def test_ordinary_values_on_their_way_out_are_not_taken_for_secrets(value: str) -> None:
    assert has_outbound_secret(value) is False
