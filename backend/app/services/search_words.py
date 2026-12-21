"""
@file search_words.py
@description 내장 도구(SVC-BLT) — 찾는 말에서 낱말을 뽑습니다. 기억 찾기와 지난 대화 찾기가 함께 씁니다.
@module backend.app.services.search_words

모델은 "내가 좋아하는 계절"처럼 사용자의 말투로 찾는데, 저장된 글은 다르게 적혀 있어 통째로는 맞지 않습니다.
그래서 조사를 떼고 뜻이 없는 말을 뺀 낱말로 찾습니다. 형태소 분석은 하지 않습니다.
"""

from collections.abc import Set

# 낱말 끝에서 떼는 조사. 긴 것부터 맞춥니다.
_PARTICLES = (
    "에서",
    "으로",
    "이랑",
    "랑",
    "은",
    "는",
    "이",
    "가",
    "을",
    "를",
    "의",
    "에",
    "도",
    "로",
    "와",
    "과",
)
# 낱말의 앞뒤에서 떼는 문장 부호.
_PUNCTUATION = ".,!?\"'"
# 뺄 말에 흔히 붙는 한 글자 조사.
_LOOSE_ENDINGS = "가는의"


def split_search_words(query: str, *, skip: Set[str] = frozenset()) -> list[str]:
    """
    찾는 말에서 낱말을 뽑습니다. 조사를 떼고, 뺄 말과 한 글자는 뺍니다.

    "내가 좋아하는 계절" → ["좋아하는", "계절"] (skip에 "내"가 있을 때)

    @param query: 찾는 말
    @param skip: 뺄 말(자기를 가리키는 말, 찾으라는 말 등)
    @returns: 찾을 낱말. 적힌 차례 그대로이고, 같은 낱말은 한 번만 넣습니다.
    """
    words: list[str] = []
    for raw in query.split():
        word = raw.strip(_PUNCTUATION)
        for particle in _PARTICLES:
            if word.endswith(particle) and len(word) > len(particle) + 1:
                word = word[: -len(particle)]
                break
        if word in skip or word.rstrip(_LOOSE_ENDINGS) in skip:
            continue
        if len(word) >= 2 and word not in words:
            words.append(word)
    return words
