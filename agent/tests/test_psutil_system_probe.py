"""
@file test_psutil_system_probe.py
@description PC 상태 조회가 쉬는 시간을 나타내는 프로세스를 사용량에 넣지 않는지 확인합니다.
@module agent.tests.test_psutil_system_probe
"""

from types import SimpleNamespace
from typing import Any

from agent.control.psutil_system_probe import counted


def test_the_idle_process_is_not_counted() -> None:
    idle = SimpleNamespace(pid=0)
    system = SimpleNamespace(pid=4)
    server = SimpleNamespace(pid=11672)
    processes: list[Any] = [idle, system, server]

    assert counted(processes) == [system, server]
