"""
@file modes.py
@description 작업 실행기 — GPU 운영 모드의 이름입니다. 모드 전환은 GPU 관리자(SCH-GPU)가 맡습니다.
@module scheduler.modes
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
