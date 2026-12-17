"""
@file gpu_libraries.py
@description 시스템 — GPU로 셈하는 데 필요한 라이브러리(cuBLAS, cuDNN)가 이 PC에 있는지 봅니다.
@module shared.system.gpu_libraries

음성 인식 서버는 이것으로 돌릴 장치를 고르고(engines/stt/gpu_libraries.py), 작업 실행기는 뜰 때 음성 인식이
GPU를 쓸지 미리 알아 GPU 메모리의 예산에서 그 몫을 뗄지 정합니다(scheduler/gpu/auto_budget.py).
"""

import sys
from collections.abc import Callable

_WINDOWS = "win32"
# CTranslate2 4.5 이상이 Windows에서 찾는 CUDA 12용 cuBLAS와 cuDNN 9의 파일 이름.
WINDOWS_GPU_LIBRARIES = ("cublas64_12.dll", "cudnn_ops64_9.dll", "cudnn_cnn64_9.dll")
# Windows가 PATH까지 찾는 보통의 차례로 불러 봅니다(CTranslate2가 부르는 방식과 같게).
_STANDARD_SEARCH = 0


def can_load_library(name: str) -> bool:
    """라이브러리 하나를 Windows가 찾을 수 있는지 불러 봅니다. 다른 운영체제에서는 살피지 않습니다."""
    # mypy가 운영체제 갈래를 알아보게 글자 그대로 견줍니다.
    if sys.platform == "win32":
        import ctypes

        try:
            ctypes.WinDLL(name, winmode=_STANDARD_SEARCH)
        except OSError:
            return False
    return True


def missing_gpu_libraries(
    *, platform: str = sys.platform, can_load: Callable[[str], bool] = can_load_library
) -> list[str]:
    """
    GPU로 돌리는 데 필요한데 찾지 못한 라이브러리를 돌려줍니다.

    @param platform: 운영체제(`sys.platform`의 값). Windows가 아니면 살피지 않습니다.
    @param can_load: 라이브러리를 불러 보는 함수
    @returns: 찾지 못한 파일 이름. 모두 있거나 살피지 않았으면 빈 목록
    """
    if platform != _WINDOWS:
        return []
    return [name for name in WINDOWS_GPU_LIBRARIES if not can_load(name)]
