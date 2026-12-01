"""
@file process_control.py
@description 프로세스 감시(SCH-WATCH) — 띄운 프로세스를 내리는 공통 절차입니다.
@module scheduler.watch.process_control
"""

import asyncio
import contextlib

from scheduler.watch.ports import ManagedProcess


async def stop_process(process: ManagedProcess, *, timeout_seconds: float) -> None:
    """
    프로세스를 내립니다. 먼저 끝내라고 요청하고, 정해진 시간 안에 듣지 않으면 강제로 끝냅니다.

    @param process: 내릴 프로세스
    @param timeout_seconds: 요청한 뒤 기다리는 시간
    """
    if process.returncode is not None:
        return

    with contextlib.suppress(ProcessLookupError):
        process.terminate()
    try:
        async with asyncio.timeout(timeout_seconds):
            await process.wait()
    except TimeoutError:
        with contextlib.suppress(ProcessLookupError):
            process.kill()
        await process.wait()
