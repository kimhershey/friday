"""
@file adapters.py
@description GPU 관리자(SCH-GPU) — nvidia-smi로 GPU 메모리를 재는 구현입니다.
@module scheduler.gpu.adapters
"""

import asyncio
import logging
import shutil
from pathlib import Path

from scheduler.gpu.ports import GpuMemory, GpuProbe

logger = logging.getLogger(__name__)

_QUERY_ARGUMENTS = ("--query-gpu=memory.used,memory.total", "--format=csv,noheader,nounits")
_DEFAULT_TIMEOUT_SECONDS = 5.0


def parse_nvidia_smi_output(output: str) -> GpuMemory | None:
    """
    nvidia-smi의 CSV 출력을 풉니다. GPU가 여러 개면 더합니다.

    @param output: "쓴 양, 전체" 꼴의 줄들(MiB)
    @returns 합친 상태. 풀 수 있는 줄이 없으면 None
    """
    used_mb = 0
    total_mb = 0
    parsed_lines = 0
    for line in output.splitlines():
        fields = [field.strip() for field in line.split(",")]
        if len(fields) != 2 or not all(field.isdigit() for field in fields):
            continue
        used_mb += int(fields[0])
        total_mb += int(fields[1])
        parsed_lines += 1

    if parsed_lines == 0:
        return None
    return GpuMemory(used_mb=used_mb, total_mb=total_mb)


class NvidiaSmiProbe(GpuProbe):
    """
    nvidia-smi를 불러 GPU 메모리를 재는 구현.

    @param executable: nvidia-smi의 위치. 비우면 PATH에서 찾습니다.
    @param timeout_seconds: 응답을 기다리는 시간
    """

    def __init__(
        self, executable: Path | None = None, *, timeout_seconds: float = _DEFAULT_TIMEOUT_SECONDS
    ) -> None:
        self._executable = executable
        self._timeout_seconds = timeout_seconds

    def _resolve_executable(self) -> str | None:
        if self._executable is not None:
            return str(self._executable)
        return shutil.which("nvidia-smi")

    async def read(self) -> GpuMemory | None:
        executable = self._resolve_executable()
        if executable is None:
            return None

        # 셸을 거치지 않고 정해진 인자로만 부릅니다.
        try:
            process = await asyncio.create_subprocess_exec(
                executable,
                *_QUERY_ARGUMENTS,
                stdin=asyncio.subprocess.DEVNULL,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.DEVNULL,
            )
        except OSError:
            logger.warning("nvidia-smi를 띄우지 못했습니다")
            return None

        try:
            async with asyncio.timeout(self._timeout_seconds):
                stdout, _stderr = await process.communicate()
        except TimeoutError:
            process.kill()
            await process.wait()
            logger.warning("nvidia-smi가 응답하지 않습니다")
            return None

        if process.returncode != 0:
            return None
        return parse_nvidia_smi_output(stdout.decode(errors="replace"))


class NullGpuProbe(GpuProbe):
    """GPU를 잴 수 없는 환경에서 쓰는 구현. 언제나 잴 수 없다고 답합니다."""

    async def read(self) -> GpuMemory | None:
        return None
