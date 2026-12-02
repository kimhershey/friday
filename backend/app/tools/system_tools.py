"""
@file system_tools.py
@description 내장 도구(SVC-BLT-01) — PC의 상태를 조회하는 도구입니다. 호스트 에이전트가 읽어 옵니다(PC-05).
@module backend.app.tools.system_tools
"""

import logging
from typing import Any, Protocol

from backend.app.schemas.system import GpuMemoryView
from backend.app.services.host_control_service import HostControlError, HostControlService
from backend.app.tools.base import Tool, ToolContext, ToolError, ToolOutput, ToolSpec
from shared.domain.tools import ExecutionLocation, PermissionGrade, ToolGroup
from shared.protocol.host_control import (
    COMMAND_SYSTEM_STATUS,
    DiskUsage,
    ProcessUsage,
    SystemStatusArguments,
    SystemStatusData,
)

logger = logging.getLogger(__name__)

# 호스트 에이전트가 상태를 읽는 데 주는 시간(초).
_STATUS_TIMEOUT_SECONDS = 10.0
_DEFAULT_PROCESS_LIMIT = 5
_MAX_PROCESS_LIMIT = 20
_UNITS = ("B", "KB", "MB", "GB", "TB")
_KILO = 1024
_BYTES_PER_MB = 1024 * 1024
_PERCENT = 100


class GpuMemoryReader(Protocol):
    """작업 실행기가 잰 GPU 메모리를 읽는 약속. 시스템 개요 서비스가 따릅니다."""

    async def read_gpu_memory(self) -> GpuMemoryView | None:
        """GPU 메모리를 읽습니다. 재지 못했거나 값이 낡았으면 None."""
        ...


def format_bytes(size: float) -> str:
    """
    바이트 수를 사람이 읽는 크기로 적습니다(예: 12.4GB).

    @param size: 바이트 수
    @returns: 단위를 붙인 크기
    """
    value = float(size)
    unit = _UNITS[0]
    for unit in _UNITS:
        if value < _KILO or unit == _UNITS[-1]:
            break
        value /= _KILO
    if unit == _UNITS[0]:
        return f"{int(value)}{unit}"
    return f"{value:.1f}{unit}"


def _share(used: int, total: int) -> int:
    """쓴 양이 전체의 몇 퍼센트인지 셉니다."""
    if total <= 0:
        return 0
    return round(used * _PERCENT / total)


def _disk_text(disk: DiskUsage) -> str:
    used = format_bytes(disk.used_bytes)
    total = format_bytes(disk.total_bytes)
    return f"{disk.mount} {used} / {total} ({_share(disk.used_bytes, disk.total_bytes)}%)"


def _process_line(index: int, process: ProcessUsage) -> str:
    """프로그램 하나를 한 줄로 적습니다."""
    count = f", 프로세스 {process.process_count}개" if process.process_count > 1 else ""
    memory = format_bytes(process.memory_bytes)
    return f"{index}. {process.name}: 메모리 {memory}, CPU {process.cpu_percent:.0f}%{count}"


def _process_lines(processes: list[ProcessUsage]) -> str:
    lines = [_process_line(index, process) for index, process in enumerate(processes, start=1)]
    return "\n".join(lines) or "(없음)"


def _gpu_text(gpu: GpuMemoryView | None) -> str:
    """GPU 메모리를 한 줄로 적습니다. 재지 못했으면 그렇다고 적습니다."""
    if gpu is None:
        return "확인하지 못했습니다(GPU가 없거나, 재는 도구가 없거나, 작업 실행기가 멈춰 있습니다)"
    used = format_bytes(gpu.used_mb * _BYTES_PER_MB)
    total = format_bytes(gpu.total_mb * _BYTES_PER_MB)
    return f"{used} / {total} ({_share(gpu.used_mb, gpu.total_mb)}%)"


def _status_text(status: SystemStatusData, gpu: GpuMemoryView | None) -> str:
    """PC의 상태를 모델이 읽을 글로 적습니다."""
    memory_share = _share(status.memory_used_bytes, status.memory_total_bytes)
    memory_used = format_bytes(status.memory_used_bytes)
    memory_total = format_bytes(status.memory_total_bytes)
    disks = ", ".join(_disk_text(disk) for disk in status.disks) or "(알 수 없음)"
    sent = format_bytes(status.network_sent_bytes_per_second)
    received = format_bytes(status.network_received_bytes_per_second)
    return (
        f"CPU: {status.cpu_percent:.0f}% (논리 코어 {status.cpu_count}개)\n"
        f"메모리: {memory_used} / {memory_total} ({memory_share}%)\n"
        f"GPU 메모리: {_gpu_text(gpu)}\n"
        f"디스크: {disks}\n"
        f"네트워크: 보내기 초당 {sent}, 받기 초당 {received}\n"
        f"실행 중인 프로세스: {status.process_count}개\n\n"
        f"[메모리를 많이 쓰는 프로그램]\n{_process_lines(status.top_by_memory)}\n\n"
        f"[CPU를 많이 쓰는 프로그램]\n{_process_lines(status.top_by_cpu)}\n\n"
        "CPU 사용률은 코어 하나를 다 쓰면 100%입니다. 같은 이름의 프로세스는 하나로 묶어 더했습니다."
    )


class SystemStatusTool(Tool):
    """PC의 CPU, 메모리, GPU 메모리, 디스크, 네트워크, 실행 중인 프로그램의 상태를 알려 주는 도구."""

    def __init__(self, *, host: HostControlService, overview: GpuMemoryReader) -> None:
        """
        @param host: 호스트 에이전트에 명령을 보내는 서비스
        @param overview: 작업 실행기가 잰 GPU 메모리를 읽는 서비스
        """
        self._host = host
        self._overview = overview
        self._spec = ToolSpec(
            name="get_system_status",
            title="PC 상태 조회",
            description=(
                "이 PC의 지금 상태를 읽습니다: CPU 사용률, 메모리, GPU 메모리, 디스크, 네트워크 속도, 그리고 메모리와 "
                "CPU를 많이 쓰는 프로그램. PC가 느린 까닭이나 무엇이 자원을 많이 쓰는지 물을 때 씁니다. "
                "값은 기억이나 짐작으로 답하지 말고 이 도구로 읽은 것만 말합니다."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "process_limit": {
                        "type": "integer",
                        "description": "많이 쓰는 순서로 알려 줄 프로그램의 수. 비우면 5개입니다.",
                        "minimum": 1,
                        "maximum": _MAX_PROCESS_LIMIT,
                    }
                },
                "additionalProperties": False,
            },
            base_grade=PermissionGrade.READ,
            group=ToolGroup.LOOKUP,
            location=ExecutionLocation.HOST_AGENT,
            unattended_allowed=True,
        )

    @property
    def spec(self) -> ToolSpec:
        """도구의 등록 항목."""
        return self._spec

    async def run(self, arguments: dict[str, Any], context: ToolContext) -> ToolOutput:
        """호스트 에이전트에 상태를 읽게 하고 글로 돌려줍니다."""
        limit = int(arguments.get("process_limit") or _DEFAULT_PROCESS_LIMIT)
        try:
            status = await self._host.run(
                COMMAND_SYSTEM_STATUS,
                SystemStatusArguments(process_limit=limit),
                SystemStatusData,
                timeout_seconds=_STATUS_TIMEOUT_SECONDS,
            )
        except HostControlError as error:
            raise ToolError(f"PC의 상태를 읽지 못했습니다. {error.detail}") from error
        summary = f"CPU {status.cpu_percent:.0f}%, 메모리 " + (
            f"{_share(status.memory_used_bytes, status.memory_total_bytes)}%"
        )
        # GPU 메모리는 작업 실행기가 잰 값을 읽습니다. 읽지 못해도 나머지 상태는 답합니다.
        gpu = await self._read_gpu_memory()
        return ToolOutput(text=_status_text(status, gpu), summary=summary)

    async def _read_gpu_memory(self) -> GpuMemoryView | None:
        """GPU 메모리를 읽습니다. DB에 닿지 못하면 모르는 것으로 둡니다."""
        try:
            return await self._overview.read_gpu_memory()
        except Exception:
            logger.warning("GPU 메모리를 읽지 못했습니다", exc_info=True)
            return None
