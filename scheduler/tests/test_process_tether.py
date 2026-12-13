"""
@file test_process_tether.py
@description 작업 실행기가 강제로 끝나면 띄운 프로세스도 끝나는지 실제 프로세스로 확인합니다(SCH-WATCH).
@module scheduler.tests.test_process_tether

Windows의 작업 개체를 쓰므로 Windows에서만 돕니다.
"""

import subprocess
import sys
import time

import psutil
import pytest

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="Windows 작업 개체")

# 작업 실행기 역할: 묶개를 만들고 자식을 띄워 묶은 뒤, 자식이 띄운 손자와 함께 식별 값을 알립니다.
_PARENT = r"""
import subprocess, sys, time
from scheduler.watch.process_tether import build_process_tether
tether = build_process_tether()
child = subprocess.Popen(
    [sys.executable, "-c",
     "import os, subprocess, sys, time;"
     "g = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)']);"
     "print(os.getpid(), g.pid, flush=True); time.sleep(60)"],
    stdout=subprocess.PIPE, text=True,
)
tether.attach(child.pid)
interpreter, grandchild = child.stdout.readline().split()
print(child.pid, interpreter, grandchild, flush=True)
time.sleep(60)
"""


def _gone(pid: int, timeout_seconds: float = 5.0) -> bool:
    deadline = time.monotonic() + timeout_seconds
    while time.monotonic() < deadline:
        if not psutil.pid_exists(pid):
            return True
        time.sleep(0.05)
    return False


def test_children_end_with_a_killed_scheduler_but_their_programs_stay() -> None:
    parent = subprocess.Popen(  # noqa: S603 — 이 파일에 적힌 고정 스크립트만 띄웁니다.
        [sys.executable, "-c", _PARENT], stdout=subprocess.PIPE, text=True
    )
    assert parent.stdout is not None
    # venv의 python.exe는 실제 인터프리터를 자식으로 한 번 더 띄우므로 둘 다 봅니다.
    child_pid, interpreter_pid, grandchild_pid = (
        int(value) for value in parent.stdout.readline().split()
    )
    try:
        # 콘솔 창을 닫거나 작업 관리자로 끝낸 것처럼 정리할 틈 없이 끝냅니다.
        parent.kill()
        parent.wait()

        # 작업 실행기가 띄운 프로세스(웹 서버 등)는 함께 끝납니다.
        assert _gone(child_pid)
        assert _gone(interpreter_pid)
        # 그 프로세스가 열어 준 프로그램(사용자의 메모장 등)은 남습니다.
        assert psutil.pid_exists(grandchild_pid)
    finally:
        for pid in (child_pid, interpreter_pid, grandchild_pid):
            if psutil.pid_exists(pid):
                psutil.Process(pid).kill()
