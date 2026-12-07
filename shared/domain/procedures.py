"""
@file procedures.py
@description 공용 낱말 — 이름을 붙여 저장한 절차(AG-07)의 한도와, 이름을 견주는 규칙입니다. DB와 백엔드가 같은 값을 씁니다.
@module shared.domain.procedures

절차는 이름 하나와, 사람의 말로 적은 단계 여러 개입니다. 실행할 때 대화 모델이 단계를 차례로 읽고
평소와 같은 도구와 승인 규칙으로 수행합니다.
"""

import unicodedata
from collections.abc import Sequence

# 저장해 둘 수 있는 절차의 수.
MAX_PROCEDURES = 50
MAX_PROCEDURE_NAME_CHARACTERS = 40
# 절차 하나의 단계 수와, 단계 하나의 글자 수.
MAX_PROCEDURE_STEPS = 12
MAX_PROCEDURE_STEP_CHARACTERS = 200


def clean_procedure_name(name: str) -> str:
    """
    절차의 이름을 다듬습니다(자모 합치기, 앞뒤와 겹친 빈칸 정리). 보이는 이름으로 씁니다.

    @param name: 받은 이름
    """
    return " ".join(unicodedata.normalize("NFC", name).split())


def procedure_key(name: str) -> str:
    """
    이름을 견주는 값으로 바꿉니다. 빈칸과 대소문자만 다른 이름은 같은 절차로 봅니다("퇴근 모드"와 "퇴근모드").

    @param name: 절차의 이름이나 사용자가 부른 말
    """
    return "".join(unicodedata.normalize("NFC", name).casefold().split())


def clean_procedure_steps(steps: Sequence[str]) -> list[str]:
    """
    단계의 글을 다듬습니다(줄바꿈과 겹친 빈칸을 한 칸으로). 빈 단계는 뺍니다.

    @param steps: 받은 단계(차례대로)
    """
    cleaned = (" ".join(unicodedata.normalize("NFC", step).split()) for step in steps)
    return [step for step in cleaned if step]


def match_procedure_names(names: Sequence[str], spoken: str) -> list[str]:
    """
    사용자가 부른 말에 맞는 절차의 이름을 고릅니다.

    같은 이름이 있으면 그것 하나만 내줍니다. 없으면 부른 말이 이름을 품거나("퇴근 모드 실행") 이름이
    부른 말을 품는("퇴근") 것을 모두 내줍니다. 하나로 좁혀지지 않으면 부른 쪽이 되물어야 합니다.

    @param names: 저장된 절차의 이름
    @param spoken: 사용자가 부른 말
    @returns: 맞는 이름(저장된 차례대로). 없으면 빈 목록
    """
    wanted = procedure_key(spoken)
    if not wanted:
        return []
    exact = [name for name in names if procedure_key(name) == wanted]
    if exact:
        return exact[:1]
    return [
        name for name in names if procedure_key(name) in wanted or wanted in procedure_key(name)
    ]
