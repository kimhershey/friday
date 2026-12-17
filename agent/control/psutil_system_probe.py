"""
@file psutil_system_probe.py
@description PC 제어와 조회(HST-CTL-04) — psutil로 CPU, 메모리, 디스크, 네트워크, 실행 중인 프로그램의 상태를 읽습니다.
@module agent.control.psutil_system_probe

사용률과 속도는 잠깐 사이를 두고 두 번 재어 얻습니다. 재는 일은 연결을 붙잡지 않도록 다른 스레드에서 합니다.
"""

import asyncio
import time
from collections.abc import Iterable
from dataclasses import dataclass

import psutil

from shared.protocol.host_control import DiskUsage, ProcessUsage, SystemStatusData

# 사용률과 속도를 재려고 두 번 읽는 사이의 시간(초).
DEFAULT_SAMPLE_SECONDS = 0.5
# 알려 주는 디스크의 최대 수.
_MAX_DISKS = 12
_UNNAMED = "(이름 없음)"


@dataclass
class _Group:
    """같은 이름의 프로세스를 묶은 것."""

    name: str
    pid: int
    largest_bytes: int
    process_count: int = 0
    memory_bytes: int = 0
    cpu_percent: float = 0.0


def _disks() -> list[DiskUsage]:
    """디스크별 사용량을 읽습니다. 읽지 못하는 것(빈 드라이브 등)은 건너뜁니다."""
    disks: list[DiskUsage] = []
    seen: set[str] = set()
    for partition in psutil.disk_partitions(all=False):
        if partition.device in seen or len(disks) >= _MAX_DISKS:
            continue
        seen.add(partition.device)
        try:
            usage = psutil.disk_usage(partition.mountpoint)
        except OSError:
            continue
        disks.append(
            DiskUsage(mount=partition.mountpoint, total_bytes=usage.total, used_bytes=usage.used)
        )
    return disks


def _usage(group: _Group) -> ProcessUsage:
    return ProcessUsage(
        name=group.name,
        pid=group.pid,
        process_count=group.process_count,
        cpu_percent=round(group.cpu_percent, 1),
        memory_bytes=group.memory_bytes,
    )


def counted(processes: Iterable[psutil.Process]) -> list[psutil.Process]:
    """
    사용량을 셀 프로세스만 고릅니다.

    Windows의 System Idle Process(번호 0)는 쉬는 시간을 나타낼 뿐 일하는 프로그램이 아닙니다. 넣으면 CPU를
    가장 많이 쓰는 프로그램으로 보여, 모델이 "System Idle Process가 CPU를 많이 쓴다"고 답했습니다.
    """
    return [process for process in processes if process.pid != 0]


def _read(process_limit: int, sample_seconds: float) -> SystemStatusData:
    """PC의 상태를 읽습니다. 잠깐 기다리므로 스레드에서 부릅니다."""
    # 1) 사용률과 속도의 기준점을 잡습니다.
    psutil.cpu_percent(interval=None)
    network_before = psutil.net_io_counters()
    processes = counted(psutil.process_iter())
    for process in processes:
        try:
            process.cpu_percent(interval=None)
        except psutil.Error:
            continue
    started = time.monotonic()
    time.sleep(sample_seconds)
    elapsed = max(time.monotonic() - started, 0.001)

    # 2) 다시 읽어 그 사이의 사용률과 속도를 얻습니다.
    cpu_percent = psutil.cpu_percent(interval=None)
    network_after = psutil.net_io_counters()
    memory = psutil.virtual_memory()

    # 3) 같은 이름의 프로세스를 묶습니다. 그 사이에 끝났거나 볼 수 없는 것은 건너뜁니다.
    groups: dict[str, _Group] = {}
    for process in processes:
        try:
            name = process.name() or _UNNAMED
            used = process.memory_info().rss
            busy = process.cpu_percent(interval=None)
        except psutil.Error:
            continue
        group = groups.setdefault(name, _Group(name=name, pid=process.pid, largest_bytes=used))
        if used > group.largest_bytes:
            group.pid = process.pid
            group.largest_bytes = used
        group.process_count += 1
        group.memory_bytes += used
        group.cpu_percent += busy

    by_memory = sorted(groups.values(), key=lambda group: group.memory_bytes, reverse=True)
    by_cpu = sorted(groups.values(), key=lambda group: group.cpu_percent, reverse=True)
    return SystemStatusData(
        cpu_percent=cpu_percent,
        cpu_count=psutil.cpu_count(logical=True) or 1,
        memory_total_bytes=memory.total,
        memory_used_bytes=memory.total - memory.available,
        disks=_disks(),
        network_sent_bytes_per_second=max(
            0.0, (network_after.bytes_sent - network_before.bytes_sent) / elapsed
        ),
        network_received_bytes_per_second=max(
            0.0, (network_after.bytes_recv - network_before.bytes_recv) / elapsed
        ),
        process_count=sum(group.process_count for group in groups.values()),
        top_by_memory=[_usage(group) for group in by_memory[:process_limit]],
        top_by_cpu=[_usage(group) for group in by_cpu[:process_limit]],
    )


class PsutilSystemProbe:
    """psutil로 PC의 상태를 읽는 구현. Windows, Linux, macOS에서 같게 돕니다."""

    def __init__(self, sample_seconds: float = DEFAULT_SAMPLE_SECONDS) -> None:
        """
        @param sample_seconds: 사용률과 속도를 재려고 두 번 읽는 사이의 시간(초)
        """
        self._sample_seconds = sample_seconds

    async def read_status(self, process_limit: int) -> SystemStatusData:
        """CPU, 메모리, 디스크, 네트워크, 실행 중인 프로그램의 지금 상태를 읽습니다."""
        return await asyncio.to_thread(_read, process_limit, self._sample_seconds)
