"""
@file test_wake_judge.py
@description 말의 첫머리를 두 번까지 받아 적어 호출인지 가리는 판정을 가짜 인식기로 확인합니다(HST-WAKE-01).
@module agent.tests.test_wake_judge
"""

import pytest

from agent.wake.wake_judge import HeardPhrase, WakeBasis, WakeJudge, WakeJudgeRules
from agent.wake.wake_phrase import WakePhrase

_AUDIO = b"\x01\x00" * 8
_RATE = 16000


class _Recognizer:
    """호출어를 알려 줬을 때와 알려 주지 않았을 때의 답을 따로 돌려주는 가짜 인식기."""

    def __init__(self, hinted: HeardPhrase, plain: HeardPhrase | None = None) -> None:
        self._hinted = hinted
        self._plain = plain or HeardPhrase("")
        self.hints: list[bool] = []

    def transcribe(self, audio: bytes, sample_rate: int, *, with_hint: bool = True) -> HeardPhrase:
        assert (audio, sample_rate) == (_AUDIO, _RATE)
        self.hints.append(with_hint)
        return self._hinted if with_hint else self._plain


def _judge(
    recognizer: _Recognizer,
    *,
    phrase: WakePhrase | None = None,
    rules: WakeJudgeRules | None = None,
) -> tuple[str | None, WakeBasis]:
    judgement = WakeJudge(recognizer, phrase or WakePhrase(), rules).judge(_AUDIO, _RATE)
    assert judgement.is_wake == (judgement.rest is not None)
    return judgement.rest, judgement.basis


def test_a_clear_call_wakes_on_the_first_look() -> None:
    recognizer = _Recognizer(HeardPhrase("프라이데이, 불 켜 줘", 0.05))

    assert _judge(recognizer) == ("불켜줘", WakeBasis.HINTED)
    # 또렷하면 한 번만 받아 적습니다.
    assert recognizer.hints == [True]


def test_the_wake_word_copied_from_the_hint_over_music_is_refused() -> None:
    # 음악에서는 알려 준 호출어를 그대로 받아 적고, 알려 주지 않으면 아무 글도 나오지 않습니다.
    recognizer = _Recognizer(HeardPhrase("프라이데이", 0.88), HeardPhrase(""))

    assert _judge(recognizer) == (None, WakeBasis.DOUBTED)
    assert recognizer.hints == [True, False]


def test_the_wake_word_copied_over_other_speech_is_refused() -> None:
    # 음악에 묻힌 영상의 말에서도 호출어를 지어냅니다. 다시 받아 적으면 딴 말이 나옵니다.
    recognizer = _Recognizer(
        HeardPhrase("프라이데이", 0.69), HeardPhrase("화면 오른쪽 위에 있는 설정")
    )

    assert _judge(recognizer) == (None, WakeBasis.DOUBTED)


@pytest.mark.parametrize(
    "plain", ["프라이데이 불 켜 줘", "프라이드에이 불 켜 줘", "Friday 불 켜 줘"]
)
def test_a_faint_call_wakes_when_the_second_look_is_close(plain: str) -> None:
    # 음악이 크게 나오는 방에서 부른 말입니다. 다시 받아 적은 글이 조금 달라도 호출어와 비슷하면 받아들입니다.
    recognizer = _Recognizer(HeardPhrase("프라이데이 불 켜 줘", 0.7), HeardPhrase(plain))

    assert _judge(recognizer) == ("불켜줘", WakeBasis.CONFIRMED)


def test_a_word_that_merely_starts_like_the_wake_word_does_not_confirm_a_copied_hint() -> None:
    # 음악에 묻힌 "프라이팬에 기름을"에서 호출어를 지어낸 경우입니다. 첫 두 글자만 같은 말로는 확인되지 않습니다.
    recognizer = _Recognizer(HeardPhrase("프라이데이", 0.75), HeardPhrase("프라이팬에 기름을"))

    assert _judge(recognizer) == (None, WakeBasis.DOUBTED)


def test_the_doubt_starts_at_the_set_chance_of_no_speech() -> None:
    rules = WakeJudgeRules(doubt_no_speech_probability=0.4)

    just_below = _Recognizer(HeardPhrase("프라이데이", 0.39))
    at_the_line = _Recognizer(HeardPhrase("프라이데이", 0.4))

    assert _judge(just_below, rules=rules) == ("", WakeBasis.HINTED)
    assert _judge(at_the_line, rules=rules) == (None, WakeBasis.DOUBTED)


def test_a_call_the_hint_swallowed_is_found_on_the_second_look() -> None:
    # 호출어를 알려 주면 그것을 이미 적은 글로 여겨 뒤의 명령만 받아 적기도 합니다.
    recognizer = _Recognizer(
        HeardPhrase("오늘 날씨 알려줘", 0.03), HeardPhrase("프라이데이 오늘 날씨 알려줘.", 0.03)
    )

    assert _judge(recognizer) == ("오늘날씨알려줘", WakeBasis.UNHINTED)


def test_the_second_look_allows_one_sound_of_difference_even_when_strict() -> None:
    # 알려 주지 않으면 호출어를 조금 다르게 받아 적는 일이 잦습니다("프라이데이"를 "프라이대이"처럼).
    one_off = _Recognizer(HeardPhrase("지금 몇 시야"), HeardPhrase("브라이데이 지금 몇 시야"))
    two_off = _Recognizer(HeardPhrase("지금 몇 시야"), HeardPhrase("브라이더이 지금 몇 시야"))

    assert _judge(one_off) == ("지금몇시야", WakeBasis.UNHINTED)
    assert _judge(two_off) == (None, WakeBasis.NO_WAKE_WORD)


def test_a_lenient_match_chosen_in_settings_also_loosens_the_second_look() -> None:
    recognizer = _Recognizer(HeardPhrase("지금 몇 시야"), HeardPhrase("브라이더이 지금 몇 시야"))

    rest, basis = _judge(recognizer, phrase=WakePhrase(min_similarity=0.8))

    assert (rest, basis) == ("지금몇시야", WakeBasis.UNHINTED)


def test_other_speech_is_looked_at_twice_and_refused() -> None:
    recognizer = _Recognizer(HeardPhrase("오늘 저녁 뭐 먹지"), HeardPhrase("오늘 저녁 뭐 먹지"))

    assert _judge(recognizer) == (None, WakeBasis.NO_WAKE_WORD)
    assert recognizer.hints == [True, False]


def test_a_word_that_only_resembles_the_wake_word_does_not_confirm_itself() -> None:
    # 다시 받아 적은 글이 호출어와 닮았어도, 알려 주고 받아 적은 글이 호출어가 아니면 확인으로 치지 않습니다.
    recognizer = _Recognizer(HeardPhrase("프라이팬에 기름을"), HeardPhrase("프라이팬에 기름을"))

    assert _judge(recognizer) == (None, WakeBasis.NO_WAKE_WORD)


def test_the_judgement_keeps_what_was_heard_for_the_log() -> None:
    recognizer = _Recognizer(HeardPhrase("프라이데이", 0.88), HeardPhrase("음악"))

    judgement = WakeJudge(recognizer, WakePhrase()).judge(_AUDIO, _RATE)

    assert (judgement.heard, judgement.heard_again) == ("프라이데이", "음악")
    assert judgement.no_speech_probability == pytest.approx(0.88)


def test_a_clear_call_keeps_no_second_text() -> None:
    judgement = WakeJudge(_Recognizer(HeardPhrase("프라이데이")), WakePhrase()).judge(_AUDIO, _RATE)

    assert judgement.heard_again is None
