"""
@file memories.py
@description 공용 낱말 — 장기 기억의 신뢰 구분과 출처입니다. DB, 백엔드, 화면이 같은 값을 씁니다.
@module shared.domain.memories

신뢰 구분은 OpenJarvis의 기억 저장소(memory/store.py, Apache-2.0)가 쓰는 세 단계를 그대로 따릅니다.
"""

from enum import StrEnum


class MemoryTrust(StrEnum):
    """
    기억의 신뢰 구분.

    AUTO는 대화에서 자동으로 뽑은 기억, TRUSTED는 사용자가 직접 넣었거나 확인한 기억,
    UNTRUSTED는 외부 자료에서 나와 사용자가 확인하기 전인 기억입니다.
    """

    AUTO = "auto"
    TRUSTED = "trusted"
    UNTRUSTED = "untrusted"


class MemorySource(StrEnum):
    """기억이 어디서 왔는지. AUTO는 대화에서 자동으로 뽑은 것, USER는 사용자가 직접 넣은 것입니다."""

    AUTO = "auto"
    USER = "user"


# 대답에 쓸 수 있는 신뢰 구분. 신뢰 안 함은 사용자가 확인하기 전까지 모델에 보내지 않습니다.
RECALLABLE_TRUSTS: frozenset[MemoryTrust] = frozenset({MemoryTrust.AUTO, MemoryTrust.TRUSTED})

# 기억 최대 건수의 처음 값. 기억 창에서 바꿀 수 있고, 넘으면 자동으로 뽑은 기억을 오래된 것부터 버립니다.
MEMORY_LIMIT_DEFAULT = 200

# 기억 최대 건수로 정할 수 있는 범위.
MEMORY_LIMIT_MIN = 10
MEMORY_LIMIT_MAX = 1000

# 기억 한 건의 최대 글자 수.
MAX_MEMORY_CHARACTERS = 200
