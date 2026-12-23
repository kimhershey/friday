"""
@file wake_judge.py
@description 호출과 듣기(HST-WAKE-01) — 말의 첫머리를 두 번까지 받아 적어 호출인지 가리는 판정입니다.
@module agent.wake.wake_judge

인식기에 호출어를 미리 알려 주면(힌트) 낯선 낱말인 호출어를 잘 받아 적지만, 두 가지 탈이 납니다.

- 음악이나 효과음처럼 말이 또렷하지 않은 소리에서는 인식기가 힌트를 그대로 받아 적어, 아무도
  부르지 않았는데 호출어가 나옵니다. 이때 인식기가 함께 알려 주는 "말이 없을 확률"이 높습니다.
- "프라이데이, 오늘 날씨 알려 줘"에서는 호출어를 이미 적은 글로 여겨 "오늘 날씨 알려 줘"만 받아 적습니다.

그래서 힌트를 주고 받아 적은 글만 믿지 않고, 필요할 때 힌트 없이 한 번 더 받아 적어 견줍니다.

1. 힌트를 준 글이 호출어로 시작하고 말이 없을 확률이 낮으면 호출입니다.
2. 힌트를 준 글이 호출어로 시작하지만 말이 없을 확률이 높으면, 힌트 없이 받아 적은 글도
   호출어와 비슷할 때만 호출입니다.
3. 힌트를 준 글이 호출어로 시작하지 않으면, 힌트 없이 받아 적은 글이 호출어로 시작할 때 호출입니다.

모델도 장치도 모르는 계산이며, 인식하는 스레드에서 불립니다.
"""

import enum
from dataclasses import dataclass
from typing import Protocol

from agent.wake.wake_phrase import WakePhrase


@dataclass(frozen=True)
class HeardPhrase:
    """
    인식기가 짧은 소리를 받아 적은 결과.

    @param text: 받아 적은 글. 알아듣지 못했으면 빈 글
    @param no_speech_probability: 이 소리에 말이 없을 확률(0~1). 인식기가 알려 주지 않으면 0
    """

    text: str
    no_speech_probability: float = 0.0


class PhraseRecognizer(Protocol):
    """짧은 소리를 글로 받아 적는 약속. 이 프로세스 안에서 도는 작은 모델이 맡습니다."""

    def transcribe(self, audio: bytes, sample_rate: int, *, with_hint: bool = True) -> HeardPhrase:
        """
        소리를 받아 적습니다. 다른 스레드에서 불립니다.

        @param audio: PCM 소리(16비트, 한 채널)
        @param sample_rate: 표본 주파수(Hz)
        @param with_hint: 인식기에 호출어를 미리 알려 줄지
        @returns: 받아 적은 글과 말이 없을 확률
        """
        ...


class WakeBasis(enum.StrEnum):
    """호출인지 아닌지를 무엇으로 가렸는지. 로그에 남겨, 불러도 반응이 없거나 잘못 불릴 때 까닭을 가립니다."""

    # 힌트를 준 글이 호출어로 시작했고 말소리가 또렷했습니다.
    HINTED = "hinted"
    # 힌트를 준 글이 호출어로 시작했고, 말소리가 흐려 힌트 없이 다시 받아 적어 확인했습니다.
    CONFIRMED = "confirmed"
    # 힌트를 준 글에는 호출어가 없었고, 힌트 없이 받아 적은 글이 호출어로 시작했습니다.
    UNHINTED = "unhinted"
    # 힌트를 준 글이 호출어로 시작했지만 말소리가 흐렸고, 힌트 없이 받아 적은 글은 호출어와 달랐습니다.
    DOUBTED = "doubted"
    # 어느 글도 호출어로 시작하지 않았습니다.
    NO_WAKE_WORD = "no_wake_word"


@dataclass(frozen=True)
class WakeJudgeRules:
    """
    두 번째 받아 적기를 언제 하고 무엇을 받아들일지 정하는 값.

    @param doubt_no_speech_probability: 힌트를 준 글이 호출어여도, 말이 없을 확률이 이 값 이상이면
        힌트 없이 다시 받아 적어 확인합니다.
    @param confirm_similarity: 그 확인에서, 힌트 없이 받아 적은 글이 호출어와 이만큼 비슷하면 받아들입니다(0~1).
    @param unhinted_similarity: 힌트를 준 글에 호출어가 없을 때, 힌트 없이 받아 적은 글이 호출어와
        이만큼 비슷하면 받아들입니다(0~1). 설정 창에서 고른 일치 문턱이 더 낮으면 그 문턱을 씁니다.
    """

    doubt_no_speech_probability: float = 0.4
    confirm_similarity: float = 0.8
    unhinted_similarity: float = 0.9


@dataclass(frozen=True)
class WakeJudgement:
    """
    말 하나를 가린 결과.

    @param rest: 호출어 뒤의 말(띄어쓰기와 문장 부호를 지운 것). 호출만 했으면 빈 글, 호출이 아니면 None
    @param basis: 무엇으로 가렸는지
    @param heard: 힌트를 주고 받아 적은 글
    @param heard_again: 힌트 없이 받아 적은 글. 다시 받아 적지 않았으면 None
    @param no_speech_probability: 힌트를 주고 받아 적을 때 인식기가 알려 준, 말이 없을 확률
    """

    rest: str | None
    basis: WakeBasis
    heard: str
    heard_again: str | None = None
    no_speech_probability: float = 0.0

    @property
    def is_wake(self) -> bool:
        """호출로 보았는지."""
        return self.rest is not None


class WakeJudge:
    """
    말의 첫머리가 호출인지 가립니다.

    @param recognizer: 첫머리를 받아 적는 인식기
    @param phrase: 호출어의 받아들이는 꼴
    @param rules: 두 번째 받아 적기의 기준. 주지 않으면 기본값을 씁니다.
    """

    def __init__(
        self,
        recognizer: PhraseRecognizer,
        phrase: WakePhrase,
        rules: WakeJudgeRules | None = None,
    ) -> None:
        self._recognizer = recognizer
        self._phrase = phrase
        self._rules = rules or WakeJudgeRules()

    def judge(self, audio: bytes, sample_rate: int) -> WakeJudgement:
        """
        소리를 받아 적어 호출인지 가립니다. 인식하는 스레드에서 불립니다.

        @param audio: 말의 첫머리(PCM, 16비트, 한 채널)
        @param sample_rate: 표본 주파수(Hz)
        @returns: 가린 결과
        """
        # 1) 호출어를 미리 알려 주고 받아 적습니다. 또렷한 말소리에서 호출어가 나왔으면 호출입니다.
        hinted = self._recognizer.transcribe(audio, sample_rate, with_hint=True)
        hinted_rest = self._phrase.rest_after(hinted.text)
        is_clear = hinted.no_speech_probability < self._rules.doubt_no_speech_probability
        if hinted_rest is not None and is_clear:
            return WakeJudgement(
                rest=hinted_rest,
                basis=WakeBasis.HINTED,
                heard=hinted.text,
                no_speech_probability=hinted.no_speech_probability,
            )

        # 2) 그 밖에는 힌트 없이 한 번 더 받아 적어 견줍니다.
        plain = self._recognizer.transcribe(audio, sample_rate, with_hint=False)
        if hinted_rest is not None:
            return self._confirm(hinted, hinted_rest, plain)
        return self._look_again(hinted, plain)

    def _confirm(self, hinted: HeardPhrase, hinted_rest: str, plain: HeardPhrase) -> WakeJudgement:
        """
        말소리가 흐린데 힌트를 준 글이 호출어였을 때, 힌트 없이 받아 적은 글로 확인합니다.

        힌트를 베낀 것이면 힌트 없이 받아 적은 글은 비거나 딴 말입니다. 정말 불렀으면 조금 달라도 호출어와 비슷합니다.
        """
        is_confirmed = self._phrase.opens(plain.text, min_similarity=self._rules.confirm_similarity)
        return WakeJudgement(
            rest=hinted_rest if is_confirmed else None,
            basis=WakeBasis.CONFIRMED if is_confirmed else WakeBasis.DOUBTED,
            heard=hinted.text,
            heard_again=plain.text,
            no_speech_probability=hinted.no_speech_probability,
        )

    def _look_again(self, hinted: HeardPhrase, plain: HeardPhrase) -> WakeJudgement:
        """힌트를 준 글에 호출어가 없을 때, 힌트 없이 받아 적은 글이 호출어로 시작하는지 봅니다."""
        # 힌트 없이는 호출어를 조금 다르게 받아 적는 일이 잦아, 엄격으로 골랐어도 자모 하나까지는 받아들입니다.
        minimum = min(self._phrase.min_similarity, self._rules.unhinted_similarity)
        plain_rest = self._phrase.rest_after(plain.text, min_similarity=minimum)
        basis = WakeBasis.UNHINTED if plain_rest is not None else WakeBasis.NO_WAKE_WORD
        return WakeJudgement(
            rest=plain_rest,
            basis=basis,
            heard=hinted.text,
            heard_again=plain.text,
            no_speech_probability=hinted.no_speech_probability,
        )
