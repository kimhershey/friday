"""
@file test_wake_phrase.py
@description 받아 적은 글의 첫머리가 호출어인지 가리는 계산을 확인합니다(HST-WAKE-01).
@module agent.tests.test_wake_phrase
"""

import pytest

from agent.wake.wake_phrase import WakePhrase, normalize_spoken_text


@pytest.mark.parametrize(
    "transcript",
    [
        "프라이데이",
        "프라이데이, 불 꺼 줘.",
        " 프라이 데이 오늘 날씨 어때?",
        "후라이데이!",
        "Friday, what time is it",
        "FRIDAY",
    ],
)
def test_speech_that_opens_with_the_wake_word_wakes(transcript: str) -> None:
    assert WakePhrase().opens(transcript)


@pytest.mark.parametrize(
    "transcript",
    [
        "",
        "오늘 프라이데이한테 물어봤어",
        "이번 주 프라이데이에 만나",
        "프라이",
        "프라이팬 어디 있지",
        "감사합니다",
    ],
)
def test_other_speech_does_not_wake(transcript: str) -> None:
    assert not WakePhrase().opens(transcript)


def test_forms_can_be_replaced() -> None:
    phrase = WakePhrase(["자비스", "Hey Jarvis"])

    assert phrase.opens("자비스, 일어나")
    assert phrase.opens("hey, jarvis")
    assert not phrase.opens("프라이데이")


def test_empty_forms_are_refused() -> None:
    with pytest.raises(ValueError, match="호출어"):
        WakePhrase([" ", "..."])


def test_normalizing_drops_spaces_and_marks() -> None:
    assert normalize_spoken_text(" 프라이 데이, OK? ") == "프라이데이ok"


def test_the_rest_after_the_wake_word_tells_a_call_from_a_command() -> None:
    phrase = WakePhrase()

    # 호출만 했으면 빈 글, 명령을 이어 말했으면 남는 말, 호출어가 아니면 None입니다.
    assert phrase.rest_after("프라이데이.") == ""
    assert phrase.rest_after("프라이데이, 불 켜 줘") == "불켜줘"
    assert phrase.rest_after("Friday, lights on") == "lightson"
    assert phrase.rest_after("불 켜 줘") is None
