"""
@file test_subprocess_shell_runner.py
@description 셸 명령 실행(HST-CTL-06)이 실제 셸에서 출력과 종료 코드를 돌려주고, 시간 제한과 그만두기에서 프로세스를 끝내는지 확인합니다(PC-04).
@module agent.tests.test_subprocess_shell_runner

이 운영체제의 실제 sh로 해가 없는 명령만 돌립니다. PowerShell 쪽은 인자를 만드는 것까지만 봅니다.
"""

import asyncio
import shutil
from pathlib import Path

import psutil
import pytest

from agent.control import subprocess_shell_runner
from agent.control.ports import ControlError
from agent.control.subprocess_shell_runner import Shell, SubprocessShellRunner, find_shell
from shared.protocol.host_control import (
    SHELL_OUTPUT_MAX_CHARACTERS,
    ControlErrorCode,
    ShellRunArguments,
)

pytestmark = pytest.mark.skipif(shutil.which("sh") is None, reason="sh가 없는 환경")

_WAIT_SECONDS = 5.0


@pytest.fixture
def home(tmp_path: Path) -> Path:
    folder = tmp_path / "home"
    folder.mkdir()
    return folder.resolve()


@pytest.fixture
def runner(home: Path) -> SubprocessShellRunner:
    return SubprocessShellRunner(home=home)


def _is_running(pid: int) -> bool:
    """프로세스가 아직 돌고 있는지 봅니다. 끝났지만 거두지 않은 것은 끝난 것으로 칩니다."""
    try:
        return psutil.Process(pid).status() != psutil.STATUS_ZOMBIE
    except psutil.NoSuchProcess:
        return False


async def _until_stopped(pid: int) -> None:
    async with asyncio.timeout(_WAIT_SECONDS):
        while _is_running(pid):
            await asyncio.sleep(0.02)


async def _read_pid(path: Path) -> int:
    """명령이 적어 둔 프로세스 번호를 읽습니다."""
    async with asyncio.timeout(_WAIT_SECONDS):
        while True:
            text = await asyncio.to_thread(lambda: path.read_text() if path.exists() else "")
            if text.strip():
                return int(text.strip())
            await asyncio.sleep(0.02)


async def test_output_and_exit_code_come_back(runner: SubprocessShellRunner, home: Path) -> None:
    result = await runner.run(ShellRunArguments(command="echo 안녕하세요; pwd"))

    assert result.stdout == f"안녕하세요\n{home}"
    assert result.stderr == ""
    assert (result.exit_code, result.is_timed_out, result.is_output_cut) == (0, False, False)
    assert (result.shell_name, result.working_directory) == ("sh", str(home))


async def test_failure_keeps_its_code_and_error_output(runner: SubprocessShellRunner) -> None:
    result = await runner.run(ShellRunArguments(command="echo 일부; echo 문제 발생 >&2; exit 3"))

    assert (result.exit_code, result.stdout, result.stderr) == (3, "일부", "문제 발생")


async def test_command_runs_in_the_folder_it_is_given(
    runner: SubprocessShellRunner, home: Path
) -> None:
    (home / "작업").mkdir()

    by_mark = await runner.run(ShellRunArguments(command="pwd", working_directory="~/작업"))
    by_path = await runner.run(ShellRunArguments(command="pwd", working_directory=str(home)))

    assert by_mark.stdout == str(home / "작업")
    assert by_path.stdout == str(home)


async def test_folder_must_exist_and_be_a_full_path(runner: SubprocessShellRunner) -> None:
    with pytest.raises(ControlError) as missing:
        await runner.run(ShellRunArguments(command="pwd", working_directory="~/없는 폴더"))
    with pytest.raises(ControlError) as relative:
        await runner.run(ShellRunArguments(command="pwd", working_directory="작업"))

    assert missing.value.code is ControlErrorCode.FAILED
    assert relative.value.code is ControlErrorCode.INVALID_ARGUMENTS


async def test_friday_settings_and_secrets_are_not_handed_to_the_command(
    runner: SubprocessShellRunner, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("FRIDAY_IF03_AGENT_BACKEND_TOKEN", "should-not-leak")
    monkeypatch.setenv("friday_db_password", "should-not-leak")
    monkeypatch.setenv("OTHER_SETTING", "kept")

    result = await runner.run(
        ShellRunArguments(command="env | grep -i -E '^(friday_|other_setting)'")
    )

    assert result.stdout == "OTHER_SETTING=kept"


async def test_command_that_waits_for_input_gets_none(runner: SubprocessShellRunner) -> None:
    result = await runner.run(ShellRunArguments(command="cat; echo 끝", seconds=5))

    assert (result.stdout, result.exit_code, result.is_timed_out) == ("끝", 0, False)


async def test_time_limit_ends_the_command_and_what_it_started(
    runner: SubprocessShellRunner, home: Path
) -> None:
    note = home / "pid.txt"
    command = f"echo 시작; sleep 30 & echo $! > '{note}'; wait"

    result = await runner.run(ShellRunArguments(command=command, seconds=0.5))

    assert (result.is_timed_out, result.exit_code) == (True, None)
    assert result.stdout == "시작"
    assert result.seconds < _WAIT_SECONDS
    await _until_stopped(await _read_pid(note))


async def test_stopping_ends_the_command_and_what_it_started(
    runner: SubprocessShellRunner, home: Path
) -> None:
    note = home / "pid.txt"
    command = f"sleep 30 & echo $! > '{note}'; wait"
    running = asyncio.create_task(runner.run(ShellRunArguments(command=command, seconds=60)))
    child = await _read_pid(note)

    running.cancel()
    with pytest.raises(asyncio.CancelledError):
        await running

    await _until_stopped(child)


async def test_process_left_behind_does_not_hold_the_answer(
    runner: SubprocessShellRunner, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(subprocess_shell_runner, "_DRAIN_SECONDS", 0.2)

    # 뒤에 남긴 프로세스가 출력을 쥐고 있어도, 명령이 끝나면 곧 답합니다.
    result = await runner.run(ShellRunArguments(command="sleep 3 & echo 먼저", seconds=10))

    assert (result.stdout, result.exit_code) == ("먼저", 0)
    assert result.seconds < 2.0


async def test_long_output_keeps_its_beginning_and_end(runner: SubprocessShellRunner) -> None:
    result = await runner.run(ShellRunArguments(command="seq 1 5000"))

    assert result.is_output_cut is True
    assert result.stdout.startswith("1\n2\n3\n")
    assert result.stdout.endswith("\n4999\n5000")
    assert "자 생략)…" in result.stdout
    assert len(result.stdout) < SHELL_OUTPUT_MAX_CHARACTERS + 100


async def test_huge_output_is_not_all_kept_in_memory(runner: SubprocessShellRunner) -> None:
    result = await runner.run(ShellRunArguments(command="seq 1 200000"))

    assert result.is_output_cut is True
    assert result.stdout.startswith("1\n2\n")
    assert result.stdout.endswith("\n200000")


async def test_output_that_is_not_utf8_still_comes_back(runner: SubprocessShellRunner) -> None:
    result = await runner.run(ShellRunArguments(command="printf 'a\\276\\310b'"))

    assert result.stdout.startswith("a")
    assert result.stdout.endswith("b")
    assert result.exit_code == 0


async def test_missing_shell_is_reported(home: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(subprocess_shell_runner, "find_shell", lambda: None)
    runner = SubprocessShellRunner(home=home)

    with pytest.raises(ControlError, match="셸을 찾지 못했습니다"):
        await runner.run(ShellRunArguments(command="echo a"))


def test_shell_of_this_system_is_found() -> None:
    shell = find_shell()

    assert shell is not None
    assert shell.name == "sh"
    assert shell.argv("echo a")[-2:] == ["-c", "echo a"]


def test_powershell_gets_the_command_after_its_preamble() -> None:
    shell = Shell(
        name="powershell",
        prefix=("powershell.exe", "-NoProfile", "-NonInteractive", "-Command"),
        preamble="$ProgressPreference = 'SilentlyContinue'; ",
    )

    argv = shell.argv("Get-Date")

    assert argv[:-1] == ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command"]
    assert argv[-1] == "$ProgressPreference = 'SilentlyContinue'; Get-Date"
