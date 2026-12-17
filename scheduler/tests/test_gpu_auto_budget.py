"""
@file test_gpu_auto_budget.py
@description 작업 실행기가 뜰 때 GPU를 재어 예산의 한도를 PC에 맞추는 일을 확인합니다.
@module scheduler.tests.test_gpu_auto_budget
"""

from pathlib import Path

from scheduler.gpu.auto_budget import (
    BUDGET_NORMAL_KEY,
    STT_DEVICE_KEY,
    TOTAL_MEMORY_KEY,
    fit_gpu_budget,
    fit_gpu_to_pc,
    stt_falls_back_to_cpu,
)
from scheduler.gpu.ports import GpuMemory
from scheduler.tests.fakes import FakeGpuProbe, build_scheduler_settings
from shared.config.settings import GpuSettings, SttEngineSettings, speech_gpu_reserve_mb
from shared.domain.operating_mode import OperatingMode

# 사용자의 PC와 같은 모양: 8GB GPU에 다른 프로그램이 1.5GB쯤 쓰는 중.
_EIGHT_GB = GpuMemory(used_mb=1500, total_mb=8192)
_ENV_TEXT = (
    "# GPU\n"
    "FRIDAY_GPU_TOTAL_MEMORY_MB=32768\n"
    "FRIDAY_GPU_BUDGET_NORMAL_MB=28672\n"
    "FRIDAY_GPU_BUDGET_YIELD_MB=9216\n"
    "FRIDAY_STT_DEVICE=auto\n"
)


def _never_on_cpu(_stt: SttEngineSettings) -> bool:
    return False


def _always_on_cpu(_stt: SttEngineSettings) -> bool:
    return True


def test_the_budget_is_what_is_free_minus_the_headroom() -> None:
    fit = fit_gpu_budget(_EIGHT_GB, headroom_mb=1024)

    assert (fit.total_mb, fit.free_mb, fit.budget_normal_mb) == (8192, 6692, 5668)


def test_a_nearly_full_gpu_gets_no_negative_budget() -> None:
    fit = fit_gpu_budget(GpuMemory(used_mb=8000, total_mb=8192), headroom_mb=1024)

    assert fit.budget_normal_mb == 0


async def test_the_pc_gpu_replaces_the_installer_guess_in_env_and_settings(
    tmp_path: Path,
) -> None:
    env_file = tmp_path / ".env"
    env_file.write_text(_ENV_TEXT, encoding="utf-8")
    environ: dict[str, str] = {}

    settings = await fit_gpu_to_pc(
        build_scheduler_settings(),
        FakeGpuProbe([_EIGHT_GB]),
        env_file=env_file,
        environ=environ,
        stt_on_cpu=_never_on_cpu,
    )

    assert (settings.gpu.total_memory_mb, settings.gpu.budget_normal_mb) == (8192, 5668)
    # 아래의 실행 단위(백엔드)도 같은 값을 읽도록 환경변수로 넘깁니다.
    assert environ == {TOTAL_MEMORY_KEY: "8192", BUDGET_NORMAL_KEY: "5668"}
    # .env에는 두 값만 고쳐 적고, 주석과 다른 줄은 그대로 둡니다.
    assert env_file.read_text(encoding="utf-8") == (
        "# GPU\n"
        "FRIDAY_GPU_TOTAL_MEMORY_MB=8192\n"
        "FRIDAY_GPU_BUDGET_NORMAL_MB=5668\n"
        "FRIDAY_GPU_BUDGET_YIELD_MB=9216\n"
        "FRIDAY_STT_DEVICE=auto\n"
    )
    # 양보 모드의 예산은 줄인 일반 모드의 예산을 넘지 않습니다.
    assert settings.gpu.budget_for(OperatingMode.YIELD) == 5668


async def test_nothing_changes_when_the_gpu_cannot_be_read(tmp_path: Path) -> None:
    env_file = tmp_path / ".env"
    env_file.write_text(_ENV_TEXT, encoding="utf-8")
    environ: dict[str, str] = {}
    original = build_scheduler_settings()

    settings = await fit_gpu_to_pc(
        original, FakeGpuProbe([]), env_file=env_file, environ=environ, stt_on_cpu=_never_on_cpu
    )

    assert settings == original
    assert environ == {}
    assert env_file.read_text(encoding="utf-8") == _ENV_TEXT


async def test_the_fit_can_be_turned_off(tmp_path: Path) -> None:
    env_file = tmp_path / ".env"
    env_file.write_text(_ENV_TEXT, encoding="utf-8")
    original = build_scheduler_settings(gpu=GpuSettings(auto_budget=False, _env_file=None))

    settings = await fit_gpu_to_pc(
        original,
        FakeGpuProbe([_EIGHT_GB]),
        env_file=env_file,
        environ={},
        stt_on_cpu=_always_on_cpu,
    )

    assert settings == original
    assert env_file.read_text(encoding="utf-8") == _ENV_TEXT


async def test_speech_recognition_on_cpu_takes_nothing_from_the_gpu_budget(
    tmp_path: Path,
) -> None:
    environ: dict[str, str] = {}
    original = build_scheduler_settings()

    settings = await fit_gpu_to_pc(
        original,
        FakeGpuProbe([_EIGHT_GB]),
        env_file=tmp_path / "없는.env",
        environ=environ,
        stt_on_cpu=_always_on_cpu,
    )

    # GPU 라이브러리가 없어 CPU로 돌 음성 인식의 몫(3GB)을 떼지 않습니다. 이번 실행에만 적용합니다.
    assert environ[STT_DEVICE_KEY] == "cpu"
    assert settings.stt.device == "cpu"
    servers = settings.speech_servers.model_copy(update={"stt_enabled": True})
    assert speech_gpu_reserve_mb(settings.gpu, servers, settings.stt, settings.tts) == 0
    assert (tmp_path / "없는.env").exists() is False


def test_only_auto_speech_recognition_without_gpu_libraries_falls_back() -> None:
    def missing() -> list[str]:
        return ["cudnn_ops64_9.dll"]

    def present() -> list[str]:
        return []

    auto = SttEngineSettings(device="auto", _env_file=None)
    cuda = SttEngineSettings(device="cuda", _env_file=None)

    assert stt_falls_back_to_cpu(auto, missing) is True
    assert stt_falls_back_to_cpu(auto, present) is False
    # 장치를 못 박았으면 그대로 따릅니다(음성 인식 서버와 같은 판단).
    assert stt_falls_back_to_cpu(cuda, missing) is False
