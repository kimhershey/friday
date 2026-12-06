"""
@file program_probe.py
@description GPU 관리자(SCH-GPU) — psutil로 켜져 있는 프로그램의 실행 파일 이름을 모읍니다(NF-03).
@module scheduler.gpu.program_probe

프라이데이가 띄운 프로세스(작업 실행기와 그 자식, 작업 실행기를 띄운 부모)는 빼고 모읍니다.
그래야 양보할 프로그램에 `python.exe`를 적어도 프라이데이 자신 때문에 양보하지 않습니다.
"""

import asyncio
import logging
import os

import psutil

from scheduler.gpu.ports import RunningProgramProbe

logger = logging.getLogger(__name__)


def _own_pids() -> set[int]:
    """작업 실행기 자신과 부모, 자식 프로세스의 번호를 모읍니다."""
    own = {os.getpid()}
    try:
        me = psutil.Process()
        own.update(process.pid for process in me.parents())
        own.update(process.pid for process in me.children(recursive=True))
    except psutil.Error:
        logger.debug("프라이데이의 프로세스를 다 알아내지 못했습니다", exc_info=True)
    return own


def _read_names() -> frozenset[str]:
    """켜져 있는 프로그램의 이름을 읽습니다. 프로세스를 훑으므로 스레드에서 부릅니다."""
    own = _own_pids()
    names: set[str] = set()
    for process in psutil.process_iter(["pid", "name"]):
        # 그 사이에 끝났거나 볼 수 없는 프로세스는 이름이 비어서 옵니다.
        name = process.info.get("name")
        if process.info.get("pid") in own or not name:
            continue
        names.add(name)
    return frozenset(names)


class PsutilProgramProbe(RunningProgramProbe):
    """psutil로 켜져 있는 프로그램을 알아내는 구현."""

    async def list_names(self) -> frozenset[str] | None:
        try:
            return await asyncio.to_thread(_read_names)
        except (psutil.Error, OSError):
            logger.warning("켜져 있는 프로그램을 읽지 못했습니다")
            return None
