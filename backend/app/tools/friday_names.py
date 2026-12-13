"""
@file friday_names.py
@description 내장 도구(SVC-BLT) — 사용자의 말이나 도구의 인자가 프라이데이 자신을 가리키는지 봅니다.
@module backend.app.tools.friday_names

작은 모델은 "프라이데이 종료", "프라이데이 최대화"에 이름이 비슷한 다른 도구(PC 전원, 창 배치)를
고르곤 합니다. 그런 도구가 승인을 묻기 전에 호출을 돌려보낼 때 씁니다(`Tool.mismatch`).
음성 인식이 띄어 적는 경우("프라이 데이")도 셉니다.
"""

import re

_FRIDAY = re.compile(r"프라이\s*데이|friday", re.IGNORECASE)
# 프라이데이를 부른 뒤 곧바로 프라이데이 화면에 할 일을 말한 것("프라이데이 최소화", "프라이데이 창 최대화",
# "프라이데이 화면 2번 모니터로", "프라이데이 다른 모니터로 옮겨").
_FRIDAY_SCREEN = re.compile(
    r"(?:프라이\s*데이|friday)\W*(?:(?:창|화면)\s*(?:을|를)?\s*)?"
    r"(?:최소화|최대화|최대와|열어|닫아|내려|올려|옮겨|이동|"
    r"(?:다른|주|\d+\s*번|두\s*번째|첫\s*번째)?\s*모니터)",
    re.IGNORECASE,
)


def mentions_friday(text: str) -> bool:
    """글에 프라이데이라는 이름이 있는지."""
    return _FRIDAY.search(text) is not None


def asks_about_friday_screen(text: str) -> bool:
    """사용자의 말이 프라이데이 자신의 화면을 열거나 내리거나 옮기라는 것인지("프라이데이 최대화")."""
    return _FRIDAY_SCREEN.search(text) is not None
