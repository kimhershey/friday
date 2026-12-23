"""
@file test_wake_phrase.py
@description 받아 적은 글의 첫머리가 호출어인지 가리는 계산을 확인합니다(HST-WAKE-01).
@module agent.tests.test_wake_phrase
"""

import pytest

from agent.wake.wake_phrase import WakePhrase, normalize_spoken_text, similarity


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


# ── 일치 문턱 ────────────────────────────────────────────


@pytest.mark.parametrize(
    ("transcript", "minimum", "rest"),
    [
        # 한 자모가 다르면(ㅍ→ㅂ) 보통부터 받아들입니다.
        ("브라이데이, 불 꺼 줘", 0.9, "불꺼줘"),
        # 두 자모가 다르면 너그러움에서만 받아들입니다.
        ("파이데이 날씨 어때", 0.8, "날씨어때"),
        ("플레이데이", 0.8, ""),
    ],
)
def test_close_transcripts_wake_when_the_match_is_relaxed(
    transcript: str, minimum: float, rest: str
) -> None:
    assert WakePhrase().rest_after(transcript) is None
    assert WakePhrase(min_similarity=minimum).rest_after(transcript) == rest


@pytest.mark.parametrize(
    "transcript",
    ["홀리데이", "프라이드", "프라이팬 어디 있지", "프라이", "오늘 프라이데이한테 물어봤어"],
)
def test_other_words_stay_asleep_even_when_relaxed(transcript: str) -> None:
    assert not WakePhrase(min_similarity=0.8).opens(transcript)


def test_match_threshold_can_change_while_listening() -> None:
    phrase = WakePhrase()
    assert not phrase.opens("브라이데이")

    phrase.set_min_similarity(0.9)

    assert phrase.min_similarity == 0.9
    assert phrase.opens("브라이데이")


@pytest.mark.parametrize("value", [0.0, -0.1, 1.2])
def test_match_threshold_out_of_range_is_refused(value: float) -> None:
    with pytest.raises(ValueError, match="일치 문턱"):
        WakePhrase(min_similarity=value)


def test_similarity_counts_jamo() -> None:
    assert similarity("프라이데이", "프라이데이") == 1.0
    assert similarity("브라이데이", "프라이데이") == pytest.approx(0.9)


def test_a_similarity_given_for_one_look_overrides_the_set_one() -> None:
    phrase = WakePhrase()

    # 정해 둔 문턱(똑같아야 함)은 그대로 두고, 이번 한 번만 너그럽게 봅니다.
    assert phrase.rest_after("브라이데이 불 켜 줘", min_similarity=0.9) == "불켜줘"
    assert phrase.opens("브라이데이", min_similarity=0.9)
    assert not phrase.opens("브라이데이")
    assert phrase.min_similarity == 1.0
