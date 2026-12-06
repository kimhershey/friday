"""
@file feedback.py
@description 공용 낱말 — 답의 평가, 고친 답, 점수의 출처입니다. DB, 백엔드, 작업자, 화면이 같은 값을 씁니다(TR-08, TR-09).
@module shared.domain.feedback

점수는 OpenJarvis의 실행 기록이 쓰는 값(0에서 1, 좋음 1.0, 나쁨 0.0)을 그대로 따릅니다.
"""

import hashlib
from enum import StrEnum

# 좋음과 나쁨의 점수.
SCORE_GOOD = 1.0
SCORE_BAD = 0.0
# 통계에서 높음과 낮음으로 묶는 경계. 높음의 경계는 표본을 뽑는 기준 점수이기도 합니다(TR-11).
SCORE_HIGH_FROM = 0.7
SCORE_LOW_BELOW = 0.4

# 고친 답의 최대 글자 수.
MAX_CORRECTION_CHARACTERS = 8000
# 한 번에 붙일 수 있는 이유 태그의 수.
MAX_REASON_TAGS = 5

# 고친 답에 함께 남기는 올바른 도구 호출(TR-09)에서 "도구를 부르지 않았어야 한다"를 뜻하는 이름.
NO_TOOL_NAME = "none"
# 올바른 도구 호출의 인자를 JSON으로 적었을 때의 최대 글자 수.
MAX_TOOL_ARGUMENTS_CHARACTERS = 4000


class FeedbackKind(StrEnum):
    """피드백의 종류."""

    # 답을 평가함(좋음, 나쁨, 0에서 1 사이의 점수).
    RATING = "rating"
    # 답을 고쳐 씀. 원래의 답에는 나쁨(0.0)을 매기고, 고친 답이 정답이 됩니다.
    CORRECTION = "correction"
    # 앞서 남긴 평가를 거둠.
    WITHDRAWAL = "withdrawal"


class ScoreOrigin(StrEnum):
    """점수를 누가 매겼는지. 사용자가 직접 남긴 것이 항상 우선합니다."""

    # 사용자가 좋음이나 나쁨을 누르거나 말함.
    USER_RATING = "user_rating"
    # 사용자가 점수를 직접 줌.
    USER_SCORE = "user_score"
    # 다시 물음, 끼어들어 정정함, 승인 거부 같은 자동 신호.
    AUTO_SIGNAL = "auto_signal"
    # 채점 모델.
    JUDGE = "judge"


USER_ORIGINS: frozenset[ScoreOrigin] = frozenset({ScoreOrigin.USER_RATING, ScoreOrigin.USER_SCORE})
# 자동 점수의 출처(TR-10). 이 출처의 점수만으로는 표본이 확정되지 않습니다.
AUTO_ORIGINS: frozenset[ScoreOrigin] = frozenset({ScoreOrigin.AUTO_SIGNAL, ScoreOrigin.JUDGE})


class ReasonTag(StrEnum):
    """나쁜 답이나 고친 답에 붙이는 이유."""

    # 사실이 틀림.
    WRONG_FACT = "wrong_fact"
    # 물은 것과 다른 답.
    OFF_TOPIC = "off_topic"
    # 시킨 일을 하지 않았거나 다르게 함.
    WRONG_ACTION = "wrong_action"
    # 도구를 잘못 고르거나 잘못 부름.
    WRONG_TOOL = "wrong_tool"
    # 너무 김.
    TOO_LONG = "too_long"
    # 너무 짧거나 빠진 내용이 있음.
    TOO_SHORT = "too_short"
    # 말투나 한국어가 어색함.
    AWKWARD = "awkward"
    # 그 밖.
    OTHER = "other"


class SampleStatus(StrEnum):
    """학습 표본의 상태(TR-11)."""

    # 사용자의 확인을 기다림.
    CANDIDATE = "candidate"
    # 학습 묶음에 들어감.
    CONFIRMED = "confirmed"
    # 학습 묶음에서 뺌.
    EXCLUDED = "excluded"
    # 평가 문항으로 보냄. 학습 묶음에는 넣지 않습니다.
    EVAL = "eval"


class SampleDecider(StrEnum):
    """표본의 상태를 누가 정했는지."""

    # 규칙이 정함. 피드백이 바뀌면 다시 정합니다.
    AUTO = "auto"
    # 사용자가 검토 화면에서 정함. 피드백이 바뀌어도 지킵니다.
    USER = "user"


class ExclusionReason(StrEnum):
    """표본을 학습 묶음에서 뺀 까닭."""

    # 사용자가 직접 뺌.
    USER = "user"
    # 질문과 답이 같은 표본이 이미 있음.
    DUPLICATE = "duplicate"


# 설정 테이블의 키. 평가와 고친 답을 모을지입니다. 정한 적이 없으면 환경변수의 초기값을 씁니다.
COLLECTION_SETTING_KEY = "feedback.collection"
# 설정 테이블의 키. 백엔드가 쓰고, 작업 실행기는 묶음을 만들 때 읽습니다.
MASKED_PHRASES_SETTING_KEY = "feedback.masked_phrases"
# 민감하다고 표시한 도구의 결과를 학습 데이터에서 뺄지. 정한 적이 없으면 뺍니다(TR-13).
EXCLUDE_SENSITIVE_TOOLS_SETTING_KEY = "feedback.exclude_sensitive_tools"
EXCLUDE_SENSITIVE_TOOLS_DEFAULT = True

_PAIR_SEPARATOR = "\0"


def pair_hash(query: str, output: str) -> str:
    """
    질문과 답의 쌍을 가리는 해시를 만듭니다. 같은 쌍은 한 번만 넣을 때 씁니다.

    @param query: 사용자의 말
    @param output: 표본의 답(고친 답이 있으면 고친 글)
    @returns: 16진수 64자
    """
    joined = f"{query.strip()}{_PAIR_SEPARATOR}{output.strip()}"
    return hashlib.sha256(joined.encode("utf-8")).hexdigest()
