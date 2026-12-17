"""
@file gpu_libraries.py
@description 음성 인식 서버 — GPU로 돌리는 데 필요한 라이브러리(cuBLAS, cuDNN)가 이 PC에 있는지 보고 돌릴 장치를 고릅니다.
@module engines.stt.gpu_libraries

CTranslate2는 GPU가 보이면 GPU를 고르지만, cuDNN이 없으면 받아 적는 도중에 프로세스가 통째로 죽습니다.
그래서 장치가 auto일 때는 모델을 올리기 전에 라이브러리를 먼저 불러 보고, 없으면 CPU로 돌립니다.
장치를 cuda로 못 박았으면 그대로 따릅니다(없으면 모델을 올릴 때 오류로 드러납니다).
"""

import sys
from collections.abc import Callable

from shared.system.gpu_libraries import WINDOWS_GPU_LIBRARIES as WINDOWS_GPU_LIBRARIES
from shared.system.gpu_libraries import can_load_library
from shared.system.gpu_libraries import missing_gpu_libraries as missing_gpu_libraries

DEVICE_AUTO = "auto"
DEVICE_CPU = "cpu"


def choose_device(
    configured: str,
    *,
    platform: str = sys.platform,
    can_load: Callable[[str], bool] = can_load_library,
) -> tuple[str, list[str]]:
    """
    설정의 장치로 실제로 돌릴 장치를 고릅니다.

    @param configured: 설정의 장치(auto, cuda, cpu)
    @param platform: 운영체제(`sys.platform`의 값)
    @param can_load: 라이브러리를 불러 보는 함수
    @returns: (돌릴 장치, CPU로 바꾸게 한 없는 라이브러리). 바꾸지 않았으면 목록이 비어 있습니다.
    """
    if configured.strip().lower() != DEVICE_AUTO:
        return configured, []
    missing = missing_gpu_libraries(platform=platform, can_load=can_load)
    if missing:
        return DEVICE_CPU, missing
    return configured, []
