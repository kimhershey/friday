"""
@file test_gpu_libraries.py
@description 음성 인식 서버가 GPU 라이브러리의 있고 없음으로 돌릴 장치를 고르는지 확인합니다.
@module engines.tests.test_gpu_libraries
"""

from engines.stt.gpu_libraries import (
    WINDOWS_GPU_LIBRARIES,
    choose_device,
    missing_gpu_libraries,
)


def _nothing(name: str) -> bool:
    return False


def _everything(name: str) -> bool:
    return True


def test_windows_without_libraries_reports_all_missing() -> None:
    assert missing_gpu_libraries(platform="win32", can_load=_nothing) == list(WINDOWS_GPU_LIBRARIES)


def test_other_systems_are_not_checked() -> None:
    assert missing_gpu_libraries(platform="linux", can_load=_nothing) == []


def test_auto_falls_back_to_cpu_when_a_library_is_missing() -> None:
    def only_cublas(name: str) -> bool:
        return name.startswith("cublas")

    device, missing = choose_device("auto", platform="win32", can_load=only_cublas)

    assert device == "cpu"
    assert missing == ["cudnn_ops64_9.dll", "cudnn_cnn64_9.dll"]


def test_auto_stays_when_libraries_are_found() -> None:
    assert choose_device(" Auto ", platform="win32", can_load=_everything) == (" Auto ", [])


def test_fixed_device_is_respected_without_checking() -> None:
    assert choose_device("cuda", platform="win32", can_load=_nothing) == ("cuda", [])
    assert choose_device("cpu", platform="win32", can_load=_nothing) == ("cpu", [])
