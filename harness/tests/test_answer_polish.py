"""
@file test_answer_polish.py
@description 답의 문장 다듬기(마크다운 지우기, 붙은 문장 떼기, 도구 이름 가리기, 끝의 권유 가리기) 단위 테스트.
@module harness.tests.test_answer_polish
"""

import pytest

from harness.parsing.answer_polish import (
    is_closing_offer,
    unglued,
    without_markdown,
    without_tool_names,
)


@pytest.mark.parametrize(
    ("written", "plain"),
    [
        (
            "1. **큐비트 사용:** 0과 1을 함께 나타냅니다.\n",
            "1. 큐비트 사용: 0과 1을 함께 나타냅니다.\n",
        ),
        ("## 요약\n", "요약\n"),
        ("* 첫째 항목\n", "- 첫째 항목\n"),
        ("- 둘째 항목\n", "- 둘째 항목\n"),
        ("`ipconfig`를 실행합니다. ", "ipconfig를 실행합니다. "),
        ("이것은 *아주* 중요합니다.", "이것은 아주 중요합니다."),
        ("**중요한 말이 문장 밖에서 닫힙니다. ", "중요한 말이 문장 밖에서 닫힙니다. "),
        (
            "[네이버](https://www.naver.com)에서 봅니다.",
            "네이버 (https://www.naver.com)에서 봅니다.",
        ),
        ("| 이름 | 값 |\n", "이름, 값\n"),
        ("|---|---|\n", ""),
        ("> 인용한 말입니다.\n", "인용한 말입니다.\n"),
        ("~~지운 말~~ 남은 말", "지운 말 남은 말"),
    ],
)
def test_markdown_marks_are_removed(written: str, plain: str) -> None:
    assert without_markdown(written) == plain


@pytest.mark.parametrize(
    "kept",
    ["2 * 3 = 6입니다.", "2*3=6입니다.", "2**3은 8입니다.", "파일 이름은 my_file_name.txt입니다."],
)
def test_arithmetic_and_names_are_left_alone(kept: str) -> None:
    assert without_markdown(kept) == kept


def test_code_block_keeps_its_text_and_loses_only_the_fence() -> None:
    written = "아래와 같습니다.\n```python\nvalue = 2 ** 3\nname = __name__\n```\n"

    assert without_markdown(written) == "아래와 같습니다.\nvalue = 2 ** 3\nname = __name__\n\n"


def test_blocks_are_kept_for_spoken_answers_but_emphasis_is_still_removed() -> None:
    written = "**함수**는 이렇게 씁니다.\n```python\nprint('안녕')\n```\n| 이름 | 값 |\n"

    kept = without_markdown(written, keeps_blocks=True)

    assert kept == "함수는 이렇게 씁니다.\n```python\nprint('안녕')\n```\n| 이름 | 값 |\n"


def test_glued_sentences_are_split() -> None:
    assert unglued("계산기를 열겠습니다.계산기를 열었습니다.") == [
        "계산기를 열겠습니다. ",
        "계산기를 열었습니다.",
    ]
    # 숫자와 주소의 점, 띄어 쓴 문장은 그대로 둡니다.
    assert unglued("값은 3.5입니다. ") == ["값은 3.5입니다. "]
    assert unglued("주소는 example.com입니다.") == ["주소는 example.com입니다."]


def test_tool_names_are_hidden() -> None:
    names = {"get_briefing", "set_briefing_place", "clock"}

    hidden = without_tool_names(
        "다른 지역은 `get_briefing` 도구에 지역 이름을 넣어 요청하십시오.", names
    )

    assert hidden == "다른 지역은 그 기능에 지역 이름을 넣어 요청하십시오."
    assert (
        without_tool_names("set_briefing_place를 쓰지 못했습니다.", names)
        == "그 기능를 쓰지 못했습니다."
    )
    # 밑줄이 없는 이름과 다른 낱말의 일부는 건드리지 않습니다.
    assert without_tool_names("clock 앱을 열었습니다.", names) == "clock 앱을 열었습니다."
    assert (
        without_tool_names("my_get_briefing_v2 파일입니다.", names)
        == "my_get_briefing_v2 파일입니다."
    )


@pytest.mark.parametrize(
    "offer",
    [
        "더 자세한 내용이 필요하시면 요청하십시오.",
        "추가로 궁금한 점이 있으시면 말씀해 주십시오.",
        "다른 도움이 필요하시면 알려 주십시오. ",
    ],
)
def test_habitual_closing_offers_are_recognised(offer: str) -> None:
    assert is_closing_offer(offer)


@pytest.mark.parametrize(
    "sentence",
    [
        "어느 창에 적을지 말씀해 주십시오.",
        "파일을 지우려면 이름을 알려 주십시오.",
        "더 자세한 내용은 화면에서 보십시오.",
    ],
)
def test_real_requests_are_not_taken_for_closing_offers(sentence: str) -> None:
    assert not is_closing_offer(sentence)
