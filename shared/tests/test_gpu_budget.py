"""
@file test_gpu_budget.py
@description 자리 배정 묶음의 GPU 메모리 셈(EX-05)을 확인합니다.
@module shared.tests.test_gpu_budget
"""

from shared.domain.gpu_budget import (
    BASE_SIZE_BYTES_KEY,
    MEASURED_GPU_MEMORY_KEY,
    BudgetModel,
    calculate_budget,
    estimate_memory,
)

_GB = 1024 * 1024 * 1024


def _model(
    model_id: str, *, measured_mb: int | None = None, size_gb: float | None = None
) -> BudgetModel:
    measurements = {MEASURED_GPU_MEMORY_KEY: measured_mb} if measured_mb is not None else {}
    size_bytes = int(size_gb * _GB) if size_gb is not None else None
    return BudgetModel(model_id=model_id, size_bytes=size_bytes, measurements=measurements)


def test_measured_memory_wins_over_file_size() -> None:
    need = estimate_memory(_model("a", measured_mb=20000, size_gb=10))

    assert need.megabytes == 20000
    assert need.is_estimated is False


def test_memory_is_estimated_from_file_size_when_not_measured() -> None:
    need = estimate_memory(_model("a", size_gb=10))

    assert need.is_estimated is True
    assert need.megabytes > 10 * 1024


def test_an_adapter_is_estimated_together_with_its_base_model() -> None:
    base_only = estimate_memory(_model("base", size_gb=10))
    adapter = BudgetModel(
        model_id="adapter",
        size_bytes=_GB // 10,
        measurements={BASE_SIZE_BYTES_KEY: 10 * _GB},
    )

    need = estimate_memory(adapter)

    # 어댑터 파일만이 아니라 바탕 모델까지 올라가는 양으로 어림합니다.
    assert need.is_estimated is True
    assert need.megabytes > base_only.megabytes


def test_unknown_size_counts_as_zero_and_estimated() -> None:
    need = estimate_memory(_model("a"))

    assert need.megabytes == 0
    assert need.is_estimated is True


def test_empty_shared_slots_borrow_the_main_model_without_extra_memory() -> None:
    main = _model("main", measured_mb=20000)

    report = calculate_budget({"chat_main": main}, total_mb=32768, budget_mb=28672)

    loads = {load.slot_name: load for load in report.slots}
    assert report.used_mb == 20000
    assert loads["chat_main"].memory_mb == 20000
    assert loads["chat_fast"].model_id == "main"
    assert loads["chat_fast"].memory_mb == 0
    assert loads["chat_fast"].shared_from == "chat_main"
    assert loads["vision"].shared_from == "chat_main"
    assert loads["stt"].model_id is None


def test_same_model_in_two_slots_is_counted_once() -> None:
    main = _model("main", measured_mb=20000)

    report = calculate_budget({"chat_main": main, "vision": main}, total_mb=32768, budget_mb=28672)

    loads = {load.slot_name: load for load in report.slots}
    assert report.used_mb == 20000
    assert loads["vision"].memory_mb == 0
    assert loads["vision"].shared_from == "chat_main"


def test_own_model_in_shared_slot_is_counted() -> None:
    report = calculate_budget(
        {
            "chat_main": _model("main", measured_mb=20000),
            "chat_fast": _model("fast", measured_mb=5000),
            "stt": _model("stt", measured_mb=1600),
        },
        total_mb=32768,
        budget_mb=28672,
    )

    assert report.used_mb == 26600
    assert report.remaining_mb == 2072
    assert report.is_within_budget is True
    assert report.over_mb == 0


def test_over_budget_reports_the_excess() -> None:
    report = calculate_budget(
        {
            "chat_main": _model("main", measured_mb=27000),
            "chat_fast": _model("fast", measured_mb=5000),
        },
        total_mb=32768,
        budget_mb=28672,
    )

    assert report.is_within_budget is False
    assert report.over_mb == 32000 - 28672
    assert report.remaining_mb == 0


def test_cpu_slots_are_not_counted() -> None:
    report = calculate_budget(
        {"embed": _model("embed", measured_mb=900), "wake_word": _model("wake", size_gb=1)},
        total_mb=32768,
        budget_mb=28672,
    )

    loads = {load.slot_name: load for load in report.slots}
    assert report.used_mb == 0
    assert loads["embed"].model_id == "embed"
    assert loads["embed"].uses_gpu is False


def test_shared_slot_stays_empty_when_main_is_empty() -> None:
    report = calculate_budget({}, total_mb=32768, budget_mb=0)

    assert report.used_mb == 0
    assert report.is_within_budget is True
    assert all(load.model_id is None for load in report.slots)
