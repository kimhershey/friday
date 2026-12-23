"""
@file wake_phrase.py
@description 호출과 듣기(HST-WAKE-01) — 받아 적은 글의 첫머리가 호출어("프라이데이")인지 가리는 계산입니다.
@module agent.wake.wake_phrase

음성 인식은 같은 낱말을 조금씩 다르게 받아 적습니다("프라이 데이", "후라이데이", "Friday").
띄어쓰기와 문장 부호를 지우고, 받아들이는 꼴 가운데 하나로 시작하는지 봅니다.
호출어는 말의 맨 앞에 있을 때만 호출로 봅니다. 대화 중에 나온 "프라이데이"로는 깨어나지 않습니다.

받아들이는 꼴과 똑같아야 하는 것이 기본입니다. 일치 문턱을 낮추면 자모(초성, 중성, 종성) 단위로
견줘 조금 다르게 받아 적은 것("브라이데이")도 받아들입니다. 문턱은 비슷한 정도(0~1)입니다.
"""

import threading
import unicodedata
from collections.abc import Sequence

# 똑같아야 받아들이는 문턱. 이 값이면 자모로 견주지 않습니다.
EXACT = 1.0
# 자모로 견줄 때, 호출어보다 이만큼 짧거나 긴 첫머리까지 봅니다(글자 수).
_LENGTH_SLACK = 1

_SYLLABLE_FIRST = 0xAC00
_SYLLABLE_LAST = 0xD7A3
_VOWELS_TIMES_FINALS = 21 * 28
_FINALS = 28

# 인식기가 "프라이데이"를 받아 적는 흔한 꼴. 설정으로 더하거나 바꿀 수 있습니다.
DEFAULT_WAKE_FORMS = ("프라이데이", "프라이대이", "후라이데이", "friday")


def normalize_spoken_text(text: str) -> str:
    """
    받아 적은 글에서 글자와 숫자만 남기고 소문자로 바꿉니다.

    @param text: 인식기가 받아 적은 글
    @returns: 띄어쓰기와 문장 부호를 지운 글
    """
    composed = unicodedata.normalize("NFC", text).lower()
    return "".join(character for character in composed if character.isalnum())


def _jamo(text: str) -> str:
    """한글 음절을 초성, 중성, 종성으로 풉니다. 초성 ㅇ과 종성 ㅇ은 다른 소리라 다른 글자로 둡니다."""
    pieces: list[str] = []
    for character in text:
        code = ord(character)
        if not _SYLLABLE_FIRST <= code <= _SYLLABLE_LAST:
            pieces.append(character)
            continue
        index = code - _SYLLABLE_FIRST
        pieces.append(chr(0x1100 + index // _VOWELS_TIMES_FINALS))
        pieces.append(chr(0x1161 + index % _VOWELS_TIMES_FINALS // _FINALS))
        final = index % _FINALS
        if final:
            pieces.append(chr(0x11A7 + final))
    return "".join(pieces)


def _distance(left: str, right: str) -> int:
    """한 글자를 넣고, 빼고, 바꾸는 데 드는 횟수(편집 거리)."""
    previous = list(range(len(right) + 1))
    for row, left_piece in enumerate(left, start=1):
        current = [row]
        for column, right_piece in enumerate(right, start=1):
            current.append(
                min(
                    previous[column] + 1,
                    current[column - 1] + 1,
                    previous[column - 1] + (left_piece != right_piece),
                )
            )
        previous = current
    return previous[-1]


def similarity(spoken: str, form: str) -> float:
    """
    두 글이 자모 단위로 얼마나 비슷한지 셉니다.

    @param spoken: 받아 적은 글(띄어쓰기와 문장 부호를 지운 것)
    @param form: 호출어의 꼴(같은 방식으로 다듬은 것)
    @returns: 0~1. 1이면 똑같습니다.
    """
    left, right = _jamo(spoken), _jamo(form)
    longest = max(len(left), len(right))
    if longest == 0:
        return 1.0
    return 1.0 - _distance(left, right) / longest


class WakePhrase:
    """
    호출어의 받아들이는 꼴들.

    @param forms: 호출어로 받아들이는 글. 띄어쓰기와 대소문자는 가리지 않습니다.
    @param min_similarity: 일치 문턱(0~1). 1이면 꼴과 똑같아야 받아들입니다.
    """

    def __init__(
        self, forms: Sequence[str] = DEFAULT_WAKE_FORMS, *, min_similarity: float = EXACT
    ) -> None:
        normalized = {normalize_spoken_text(form) for form in forms}
        # 긴 꼴부터 견줘, 짧은 꼴이 긴 꼴의 앞부분일 때도 남는 말을 바르게 자릅니다.
        self._forms = sorted((form for form in normalized if form), key=len, reverse=True)
        if not self._forms:
            raise ValueError("호출어가 비어 있습니다")
        # 설정 창에서 바꾸는 스레드와 인식하는 스레드가 함께 읽습니다.
        self._lock = threading.Lock()
        self._min_similarity = EXACT
        self.set_min_similarity(min_similarity)

    @property
    def min_similarity(self) -> float:
        """지금의 일치 문턱."""
        with self._lock:
            return self._min_similarity

    def set_min_similarity(self, value: float) -> None:
        """
        일치 문턱을 바꿉니다. 다음에 받아 적은 글부터 따릅니다.

        @param value: 0보다 크고 1 이하
        @raises ValueError: 범위를 벗어났을 때
        """
        if not 0 < value <= EXACT:
            raise ValueError("일치 문턱은 0보다 크고 1 이하여야 합니다")
        with self._lock:
            self._min_similarity = value

    def opens(self, transcript: str, *, min_similarity: float | None = None) -> bool:
        """
        받아 적은 글이 호출어로 시작하는지 봅니다.

        @param transcript: 인식기가 받아 적은 글
        @param min_similarity: 이번에만 쓸 일치 문턱(0~1). 비우면 정해 둔 문턱을 씁니다.
        @returns: 첫머리가 호출어면 True
        """
        return self.rest_after(transcript, min_similarity=min_similarity) is not None

    def rest_after(self, transcript: str, *, min_similarity: float | None = None) -> str | None:
        """
        받아 적은 글이 호출어로 시작하면, 호출어 뒤에 남는 말을 돌려줍니다.

        @param transcript: 인식기가 받아 적은 글
        @param min_similarity: 이번에만 쓸 일치 문턱(0~1). 비우면 정해 둔 문턱을 씁니다.
        @returns: 호출어 뒤의 글(띄어쓰기와 문장 부호를 지운 것). 호출만 했으면 빈 글,
            호출어로 시작하지 않으면 None
        """
        spoken = normalize_spoken_text(transcript)
        for form in self._forms:
            if spoken.startswith(form):
                return spoken[len(form) :]
        minimum = self.min_similarity if min_similarity is None else min_similarity
        if minimum >= EXACT or not spoken:
            return None
        return self._closest_rest(spoken, minimum)

    def _closest_rest(self, spoken: str, minimum: float) -> str | None:
        """
        첫머리를 꼴과 자모로 견줘, 문턱 이상으로 가장 비슷한 첫머리 뒤의 말을 돌려줍니다.

        첫머리의 길이는 꼴의 글자 수에서 앞뒤로 한 글자까지 봅니다. 같은 정도로 비슷하면 꼴과 길이가
        같은 쪽을 고릅니다.
        """
        best: tuple[float, int, int] | None = None  # (비슷한 정도, -길이 차이, 첫머리 길이)
        for form in self._forms:
            shortest = max(1, len(form) - _LENGTH_SLACK)
            longest = min(len(spoken), len(form) + _LENGTH_SLACK)
            for length in range(shortest, longest + 1):
                score = similarity(spoken[:length], form)
                if score < minimum:
                    continue
                candidate = (score, -abs(length - len(form)), length)
                if best is None or candidate > best:
                    best = candidate
        if best is None:
            return None
        return spoken[best[2] :]
