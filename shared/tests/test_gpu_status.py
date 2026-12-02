"""
@file test_gpu_status.py
@description 작업 실행기가 잰 GPU 메모리를 적고 푸는 모양을 확인합니다.
@module shared.tests.test_gpu_status
"""

from datetime import UTC, datetime, timedelta

from shared.domain.gpu_status import GpuMemoryStatus, parse_gpu_memory_status

_NOON = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)


def test_measured_value_survives_the_round_trip_through_the_setting() -> None:
    status = GpuMemoryStatus(measured_at=_NOON, used_mb=22630, total_mb=32768)

    restored = parse_gpu_memory_status(status.to_setting())

    assert restored == status
    assert restored is not None and restored.is_available is True


def test_unmeasurable_gpu_is_kept_apart_from_a_missing_value() -> None:
    status = GpuMemoryStatus(measured_at=_NOON, used_mb=None, total_mb=None)

    restored = parse_gpu_memory_status(status.to_setting())

    # 잰 시각은 남고, 값만 없습니다(GPU나 재는 도구가 없음).
    assert restored == status
    assert restored is not None and restored.is_available is False


def test_broken_settings_are_refused() -> None:
    assert parse_gpu_memory_status(None) is None
    assert parse_gpu_memory_status("22630") is None
    assert parse_gpu_memory_status({"used_mb": 1, "total_mb": 2}) is None
    assert parse_gpu_memory_status({"measured_at": "어제", "used_mb": 1, "total_mb": 2}) is None
    # 시간대가 없는 시각은 지금과 견줄 수 없습니다.
    naive = {"measured_at": "2026-12-01T12:00:00", "used_mb": 1, "total_mb": 2}
    assert parse_gpu_memory_status(naive) is None


def test_odd_numbers_count_as_unmeasured() -> None:
    odd = {"measured_at": _NOON.isoformat(), "used_mb": -5, "total_mb": True}

    restored = parse_gpu_memory_status(odd)

    assert restored is not None
    assert (restored.used_mb, restored.total_mb, restored.is_available) == (None, None, False)


def test_zero_total_is_not_a_usable_measurement() -> None:
    status = GpuMemoryStatus(measured_at=_NOON, used_mb=0, total_mb=0)

    assert status.is_available is False


def test_old_values_go_stale() -> None:
    status = GpuMemoryStatus(measured_at=_NOON, used_mb=1, total_mb=2)

    assert status.is_fresh(_NOON + timedelta(seconds=15), 15.0) is True
    assert status.is_fresh(_NOON + timedelta(seconds=16), 15.0) is False
