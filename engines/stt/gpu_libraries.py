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

DEVICE_AUTO = "auto"
DEVICE_CPU = "cpu"
_WINDOWS = "win32"
# CTranslate2 4.5 이상이 Windows에서 찾는 CUDA 12용 cuBLAS와 cuDNN 9의 파일 이름.
WINDOWS_GPU_LIBRARIES = ("cublas64_12.dll", "cudnn_ops64_9.dll", "cudnn_cnn64_9.dll")
# Windows가 PATH까지 찾는 보통의 차례로 불러 봅니다(CTranslate2가 부르는 방식과 같게).
_STANDARD_SEARCH = 0


def _can_load(name: str) -> bool:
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
    *, platform: str = sys.platform, can_load: Callable[[str], bool] = _can_load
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


def choose_device(
    configured: str,
    *,
    platform: str = sys.platform,
    can_load: Callable[[str], bool] = _can_load,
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
