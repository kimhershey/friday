"""
@file test_gpu_plan.py
@description 띄워 둘 추론 서버를 고르는 계산과 nvidia-smi 출력 풀기를 확인합니다.
@module scheduler.tests.test_gpu_plan
"""

from pathlib import Path

from scheduler.gpu.adapters import NullGpuProbe, NvidiaSmiProbe, parse_nvidia_smi_output
from scheduler.gpu.plan import ModelSource, plan_servers, without_projector
from scheduler.gpu.ports import GpuMemory
from shared.domain.gpu_budget import MEASURED_GPU_MEMORY_KEY, BudgetModel, calculate_budget

_PORTS = {"chat_main": 8101, "chat_fast": 8102}


def _budget_model(model_id: str, memory_mb: int) -> BudgetModel:
    return BudgetModel(
        model_id=model_id, size_bytes=None, measurements={MEASURED_GPU_MEMORY_KEY: memory_mb}
    )


def _source(model_id: str) -> ModelSource:
    return ModelSource(
        model_id=model_id, storage_key=f"models/{model_id}/model.gguf", context_size=32768
    )


def test_only_slots_with_own_model_get_a_server() -> None:
    report = calculate_budget(
        {"chat_main": _budget_model("main", 20000), "stt": _budget_model("stt", 1600)},
        total_mb=32768,
        budget_mb=28672,
    )

    result = plan_servers(report, {"chat_main": _source("main"), "stt": _source("stt")}, _PORTS)

    # 빈 chat_fast는 주 대화 서버를 함께 쓰고, stt는 대화 추론 서버가 아닙니다.
    assert [(plan.slot, plan.port) for plan in result.plans] == [("chat_main", 8101)]
    assert result.plans[0].source.model_id == "main"
    assert result.over_budget_slots == ()


def test_two_chat_models_get_two_servers() -> None:
    report = calculate_budget(
        {"chat_main": _budget_model("main", 20000), "chat_fast": _budget_model("fast", 5000)},
        total_mb=32768,
        budget_mb=28672,
    )

    result = plan_servers(
        report, {"chat_main": _source("main"), "chat_fast": _source("fast")}, _PORTS
    )

    assert [plan.slot for plan in result.plans] == ["chat_main", "chat_fast"]


def test_same_model_in_both_slots_gets_one_server() -> None:
    main = _budget_model("main", 20000)
    report = calculate_budget(
        {"chat_main": main, "chat_fast": main}, total_mb=32768, budget_mb=28672
    )

    result = plan_servers(
        report, {"chat_main": _source("main"), "chat_fast": _source("main")}, _PORTS
    )

    assert [plan.slot for plan in result.plans] == ["chat_main"]


def test_slots_over_budget_are_left_out_from_the_back() -> None:
    report = calculate_budget(
        {
            "chat_main": _budget_model("main", 8000),
            "chat_fast": _budget_model("fast", 5000),
            "stt": _budget_model("stt", 1000),
        },
        total_mb=32768,
        budget_mb=9216,
    )

    result = plan_servers(
        report, {"chat_main": _source("main"), "chat_fast": _source("fast")}, _PORTS
    )

    # 주 대화를 올리면 빠른 대답은 들지 않지만, 뒤의 작은 자리는 남은 예산에 듭니다.
    assert [plan.slot for plan in result.plans] == ["chat_main"]
    assert result.over_budget_slots == ("chat_fast",)


def test_a_vision_projector_rides_on_the_main_chat_server() -> None:
    report = calculate_budget(
        {"chat_main": _budget_model("main", 3000), "vision": _budget_model("mmproj", 1600)},
        total_mb=8192,
        budget_mb=6144,
    )
    projector = _source("mmproj")

    result = plan_servers(
        report,
        {"chat_main": _source("main"), "vision": projector},
        _PORTS,
        {"vision": projector},
    )

    # 화면 읽기 자리는 서버를 따로 띄우지 않고, 주 대화 서버가 프로젝터와 함께 뜹니다.
    assert [plan.slot for plan in result.plans] == ["chat_main"]
    assert result.plans[0].source.projector_storage_key == "models/mmproj/model.gguf"
    assert without_projector(result.plans[0]).source.projector_storage_key is None


def test_a_projector_over_budget_is_not_attached() -> None:
    report = calculate_budget(
        {"chat_main": _budget_model("main", 3000), "vision": _budget_model("mmproj", 1600)},
        total_mb=8192,
        budget_mb=4096,
    )
    projector = _source("mmproj")

    result = plan_servers(
        report,
        {"chat_main": _source("main"), "vision": projector},
        _PORTS,
        {"vision": projector},
    )

    assert result.plans[0].source.projector_storage_key is None
    assert result.over_budget_slots == ("vision",)


def test_model_without_file_gets_no_server() -> None:
    report = calculate_budget(
        {"chat_main": _budget_model("main", 8000)}, total_mb=32768, budget_mb=28672
    )

    result = plan_servers(report, {}, _PORTS)

    assert result.plans == ()


def test_nvidia_smi_output_is_summed_over_gpus() -> None:
    assert parse_nvidia_smi_output("1024, 32768\n") == GpuMemory(used_mb=1024, total_mb=32768)
    assert parse_nvidia_smi_output("100, 8192\n200, 8192\n") == GpuMemory(
        used_mb=300, total_mb=16384
    )
    assert parse_nvidia_smi_output("") is None
    assert parse_nvidia_smi_output("[N/A], [N/A]\n") is None


async def test_probe_without_tool_reads_nothing() -> None:
    assert await NullGpuProbe().read() is None
    # 없는 실행 파일을 가리키면 잴 수 없다고 답하고 오류를 올리지 않습니다.
    assert await NvidiaSmiProbe(Path("/nonexistent/nvidia-smi")).read() is None
