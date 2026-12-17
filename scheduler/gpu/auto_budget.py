"""
@file auto_budget.py
@description GPU 관리자(SCH-GPU) — 작업 실행기가 뜰 때 GPU의 실제 크기와 여유를 재어, 예산의 한도를 이 PC에 맞춥니다.
@module scheduler.gpu.auto_budget

설치할 때 적은 GPU 예산(`FRIDAY_GPU_*`)은 어림이라 이 PC의 GPU보다 클 수 있습니다(8GB GPU에 32GB).
그러면 예산 셈은 들어간다고 보는데 실제로는 메모리가 모자라 서버가 뜨지 않거나, 모델 창에 없는 메모리가 보입니다.
그래서 뜰 때, 프라이데이가 아직 GPU에 아무것도 올리지 않은 때에 nvidia-smi로 재어:
- 전체 크기(`FRIDAY_GPU_TOTAL_MEMORY_MB`)는 잰 크기로 둡니다.
- 일반 모드의 예산(`FRIDAY_GPU_BUDGET_NORMAL_MB`)은 지금 비어 있는 메모리에서 남겨 둘 몫(`auto_headroom_mb`)을
  뺀 만큼으로 둡니다. 다른 프로그램과 프라이데이의 화면이 쓸 메모리를 남깁니다.
- 음성 인식을 auto로 두었는데 GPU 라이브러리가 없어 CPU로 돌 것이면, 그 서버의 몫을 예산에서 떼지 않도록
  이번 실행에서는 장치를 cpu로 둡니다(음성 인식 서버도 어차피 CPU로 돕니다).
예산의 두 값은 데이터 폴더의 `.env`에 고쳐 적어 다음에 열어 봐도 보이게 하고, 지금 뜨는 작업 실행기와 그 아래의
실행 단위(백엔드 등)에는 환경변수로 넘깁니다. 장치는 PC에 라이브러리를 깔면 달라지므로 `.env`에 적지 않습니다.
GPU를 재지 못했으면(nvidia-smi가 없음) 아무것도 바꾸지 않습니다. `FRIDAY_GPU_AUTO_BUDGET=false`면 하지 않습니다.
"""

import logging
import os
from collections.abc import Callable, MutableMapping
from dataclasses import dataclass, replace
from pathlib import Path

from scheduler.gpu.ports import GpuMemory, GpuProbe
from scheduler.settings import SchedulerSettings
from shared.config.env_text import set_values
from shared.config.settings import SttEngineSettings
from shared.system.gpu_libraries import missing_gpu_libraries

logger = logging.getLogger(__name__)

TOTAL_MEMORY_KEY = "FRIDAY_GPU_TOTAL_MEMORY_MB"
BUDGET_NORMAL_KEY = "FRIDAY_GPU_BUDGET_NORMAL_MB"
STT_DEVICE_KEY = "FRIDAY_STT_DEVICE"
_STT_AUTO = "auto"
_STT_CPU = "cpu"


@dataclass(frozen=True)
class GpuFit:
    """
    이 PC에 맞춘 GPU 예산.

    @param total_mb: 잰 전체 메모리(MB)
    @param budget_normal_mb: 일반 모드에서 자리의 모델이 쓸 수 있는 메모리의 한도(MB)
    @param free_mb: 잴 때 비어 있던 메모리(MB). 알리는 데만 씁니다.
    """

    total_mb: int
    budget_normal_mb: int
    free_mb: int


def fit_gpu_budget(memory: GpuMemory, headroom_mb: int) -> GpuFit:
    """
    잰 GPU 메모리로 예산의 한도를 정합니다.

    @param memory: 잰 GPU 메모리
    @param headroom_mb: 다른 프로그램과 프라이데이의 화면이 쓸 몫으로 남길 메모리(MB)
    @returns 전체 크기와 일반 모드의 예산
    """
    free_mb = max(memory.total_mb - memory.used_mb, 0)
    return GpuFit(
        total_mb=memory.total_mb,
        budget_normal_mb=max(free_mb - headroom_mb, 0),
        free_mb=free_mb,
    )


def stt_falls_back_to_cpu(
    stt: SttEngineSettings, missing: Callable[[], list[str]] = missing_gpu_libraries
) -> bool:
    """
    음성 인식이 auto인데 GPU 라이브러리가 없어 CPU로 돌 것인지 봅니다(음성 인식 서버와 같은 판단).

    @param stt: 음성 인식 서버의 설정
    @param missing: 없는 GPU 라이브러리를 찾는 함수
    """
    if stt.device.strip().lower() != _STT_AUTO:
        return False
    return bool(missing())


def write_env_values(env_file: Path, values: dict[str, str]) -> bool:
    """
    `.env`에 변수의 값을 고쳐 적습니다. 다른 줄과 주석은 그대로 둡니다. 파일이 없으면 만들지 않습니다.

    @returns 고쳐 적었으면 True
    """
    if not env_file.is_file():
        return False
    text = env_file.read_text(encoding="utf-8")
    updated = set_values(text, values)
    if updated == text:
        return False
    # 다 쓴 뒤에 바꿔 끼워, 쓰다 멈춰도 반쯤 쓴 파일이 남지 않게 합니다.
    temporary = env_file.with_name(env_file.name + ".tmp")
    temporary.write_text(updated, encoding="utf-8")
    temporary.replace(env_file)
    return True


async def fit_gpu_to_pc(
    settings: SchedulerSettings,
    probe: GpuProbe,
    *,
    env_file: Path,
    environ: MutableMapping[str, str] = os.environ,
    stt_on_cpu: Callable[[SttEngineSettings], bool] = stt_falls_back_to_cpu,
) -> SchedulerSettings:
    """
    GPU를 재어 예산의 한도를 이 PC에 맞춥니다. 작업 실행기가 실행 단위를 띄우기 전에 부릅니다.

    @param settings: 읽어 둔 작업 실행기 설정
    @param probe: GPU 메모리를 재는 도구
    @param env_file: 고쳐 적을 `.env`(데이터 폴더의 것)
    @param environ: 아래의 실행 단위가 물려받을 환경변수
    @param stt_on_cpu: 음성 인식이 CPU로 돌 것인지 보는 함수
    @returns PC에 맞춘 설정. 재지 못했거나 꺼 두었으면 받은 그대로
    """
    gpu = settings.gpu
    if not gpu.auto_budget:
        return settings

    updated = settings
    # 1) 음성 인식이 CPU로 돌 것이면 그 몫을 예산에서 떼지 않습니다. 이번 실행에만 적용합니다.
    if stt_on_cpu(settings.stt):
        environ[STT_DEVICE_KEY] = _STT_CPU
        updated = replace(updated, stt=settings.stt.model_copy(update={"device": _STT_CPU}))
        logger.info(
            "GPU 라이브러리가 없어 음성 인식은 CPU로 돌리고, GPU 예산에서 그 몫을 떼지 않습니다."
        )

    # 2) GPU를 재어 전체 크기와 일반 모드의 예산을 맞춥니다.
    memory = await probe.read()
    if memory is None or memory.total_mb <= 0:
        logger.info("GPU 메모리를 재지 못해 적어 둔 예산을 그대로 씁니다.")
        return updated
    fit = fit_gpu_budget(memory, gpu.auto_headroom_mb)
    values = {
        TOTAL_MEMORY_KEY: str(fit.total_mb),
        BUDGET_NORMAL_KEY: str(fit.budget_normal_mb),
    }
    environ.update(values)
    try:
        written = write_env_values(env_file, values)
    except OSError:
        logger.warning("GPU 예산을 .env에 고쳐 적지 못했습니다. 이번 실행에만 맞춘 값을 씁니다.")
        written = False
    logger.info(
        "GPU 예산을 이 PC에 맞췄습니다: 전체 %dMB, 비어 있던 %dMB, 일반 모드 예산 %dMB%s",
        fit.total_mb,
        fit.free_mb,
        fit.budget_normal_mb,
        " (.env에 적음)" if written else "",
    )
    fitted_gpu = gpu.model_copy(
        update={"total_memory_mb": fit.total_mb, "budget_normal_mb": fit.budget_normal_mb}
    )
    return replace(updated, gpu=fitted_gpu)
