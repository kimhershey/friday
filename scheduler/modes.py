"""
@file modes.py
@description 작업 실행기 — GPU 운영 모드의 이름입니다. 모드 전환은 GPU 관리자(SCH-GPU)가 맡습니다.
@module scheduler.modes

이름 자체는 백엔드도 쓰므로 공용 낱말(`shared.domain`)에 있고, 여기서는 그대로 내보냅니다.
"""

from shared.domain.operating_mode import OperatingMode

__all__ = ["OperatingMode"]
