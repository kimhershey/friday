"""
@file operating_mode.py
@description 공용 낱말(CMN) — GPU 운영 모드의 이름입니다.
@module shared.domain.operating_mode
"""

from enum import StrEnum


class OperatingMode(StrEnum):
    """
    GPU 운영 모드.

    NORMAL은 프라이데이가 GPU를 다 쓰는 상태, YIELD는 게임 같은 다른 프로그램에 양보한 상태,
    MINIMAL은 대화 모델을 내리고 최소 기능만 두는 상태입니다.
    """

    NORMAL = "normal"
    YIELD = "yield"
    MINIMAL = "minimal"


# 상황 정보 블록에 적는 이름.
OPERATING_MODE_LABELS: dict[OperatingMode, str] = {
    OperatingMode.NORMAL: "일반",
    OperatingMode.YIELD: "양보",
    OperatingMode.MINIMAL: "최소",
}
