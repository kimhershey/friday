"""
@file subprocess_shell_runner.py
@description PC 제어와 조회(HST-CTL-06) — 셸 명령을 돌리고 출력과 종료 코드를 돌려줍니다(PC-04).
@module agent.control.subprocess_shell_runner

지키는 것:
- 권한 등급의 판정과 승인은 백엔드가 이미 마쳤습니다. 여기서는 받은 명령을 그대로 돌립니다.
- 프라이데이의 환경변수(토큰, 접속 정보)는 명령에 넘기지 않습니다.
- 입력은 받지 않습니다. 입력을 기다리는 명령은 입력 없이 끝납니다.
- 시간이 지나거나 그만두라는 요청을 받으면 명령과 그 명령이 띄운 프로세스를 모두 끝냅니다.
- 출력은 정한 크기까지만 쥐고, 길면 앞과 뒤만 돌려줍니다.
"""

import asyncio
import contextlib
import locale
import os
import shutil
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path

import psutil

from agent.control.ports import ControlError
from shared.protocol.host_control import (
    SHELL_OUTPUT_MAX_CHARACTERS,
    ControlErrorCode,
    ShellRunArguments,
    ShellRunData,
)

# 명령에 넘기지 않는 환경변수의 머리말(대문자로 견줌).
_HIDDEN_ENVIRONMENT_PREFIX = "FRIDAY_"
# 출력 하나에서 쥐고 있는 앞부분과 뒷부분의 크기.
_HEAD_BYTES = 64 * 1024
_TAIL_BYTES = 64 * 1024
_READ_BYTES = 16 * 1024
# 돌려주는 글에서 앞부분이 차지하는 몫(나머지는 뒷부분).
_HEAD_SHARE = 3
# 명령이 끝난 뒤 출력이 마저 오기를 기다리는 시간(초). 뒤에 남긴 프로세스가 출력을 쥐고 있을 수 있습니다.
_DRAIN_SECONDS = 2.0
# 명령이 끝났는지 살펴보는 간격(초).
_EXIT_POLL_SECONDS = 0.05
_CUT_MARK = "\n…(가운데 {count}자 생략)…\n"
_HOME_MARK = "~"
_SEPARATORS = ("/", "\\")

# PowerShell의 출력을 UTF-8로 맞추고, 진행 표시가 오류 출력에 섞이지 않게 합니다.
_POWERSHELL_PREAMBLE = (
    "$ProgressPreference = 'SilentlyContinue'; "
    "try { [Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false); "
    "$OutputEncoding = [Console]::OutputEncoding } catch { }; "
)

_NO_SHELL = "이 PC에서 셸을 찾지 못했습니다."
_NOT_ABSOLUTE = "폴더는 드라이브나 사용자 폴더(~)부터 적은 전체 경로여야 합니다: {path}"
_NOT_FOLDER = "폴더가 없습니다: {path}"
_NOT_STARTED = "명령을 시작하지 못했습니다: {reason}"


@dataclass(frozen=True)
class Shell:
    """
    명령을 넘길 셸.

    @param name: 결과에 적을 이름
    @param prefix: 명령 앞에 놓는 실행 파일과 인자
    @param preamble: 명령 앞에 붙이는 준비 구문
    """

    name: str
    prefix: tuple[str, ...]
    preamble: str = ""

    def argv(self, command: str) -> list[str]:
        """명령을 돌릴 실행 인자를 만듭니다."""
        return [*self.prefix, self.preamble + command]


def find_shell() -> Shell | None:
    """
    이 운영체제의 셸을 찾습니다. Windows는 PowerShell, 그 밖은 sh입니다.

    @returns: 찾은 셸, 없으면 None
    """
    if sys.platform == "win32":
        executable = shutil.which("powershell.exe") or shutil.which("pwsh.exe")
        if executable is None:
            return None
        prefix = (executable, "-NoLogo", "-NoProfile", "-NonInteractive", "-Command")
        return Shell(name="powershell", prefix=prefix, preamble=_POWERSHELL_PREAMBLE)
    else:
        executable = shutil.which("sh")
        if executable is None:
            return None
        return Shell(name="sh", prefix=(executable, "-c"))


class _Capture:
    """출력 하나를 쥐는 그릇. 앞부분과 뒷부분만 남기고 가운데는 버립니다."""

    def __init__(self) -> None:
        self._head = bytearray()
        self._tail = bytearray()
        self._dropped = 0

    def feed(self, chunk: bytes) -> None:
        """읽은 조각을 넣습니다."""
        room = _HEAD_BYTES - len(self._head)
        self._head += chunk[:room]
        self._tail += chunk[room:] if room > 0 else chunk
        overflow = len(self._tail) - _TAIL_BYTES
        if overflow > 0:
            del self._tail[:overflow]
            self._dropped += overflow

    def text(self) -> tuple[str, bool]:
        """
        쥔 출력을 글로 바꾸고, 길면 앞과 뒤만 남깁니다.

        @returns: (글, 가운데를 뺐는지)
        """
        if self._dropped:
            # 가운데가 빠진 곳에서 글자가 잘렸을 수 있어 너그럽게 풉니다.
            head = self._head.decode("utf-8", errors="replace")
            tail = self._tail.decode("utf-8", errors="replace")
            text = head + _CUT_MARK.format(count=self._dropped) + tail
            return _clip(text)[0], True
        return _clip(_decode(bytes(self._head + self._tail)))


def _decode(data: bytes) -> str:
    """출력을 글로 풉니다. UTF-8이 아니면 이 PC의 기본 글자 집합으로 풉니다."""
    fallback = "oem" if sys.platform == "win32" else locale.getpreferredencoding(False)
    for encoding in ("utf-8", fallback):
        try:
            return data.decode(encoding)
        except (UnicodeDecodeError, LookupError):
            continue
    return data.decode("utf-8", errors="replace")


def _clip(text: str) -> tuple[str, bool]:
    """글이 길면 앞과 뒤만 남깁니다. 명령의 결과는 대개 끝에 있어 뒤를 더 많이 남깁니다."""
    text = text.replace("\r\n", "\n").rstrip()
    extra = len(text) - SHELL_OUTPUT_MAX_CHARACTERS
    if extra <= 0:
        return text, False
    head_length = SHELL_OUTPUT_MAX_CHARACTERS // _HEAD_SHARE
    tail_length = SHELL_OUTPUT_MAX_CHARACTERS - head_length
    cut = text[:head_length] + _CUT_MARK.format(count=extra) + text[-tail_length:]
    return cut, True


async def _wait_exit(process: asyncio.subprocess.Process) -> None:
    """
    명령의 프로세스가 끝나기를 기다립니다.

    `process.wait()`는 Python 3.12에서 출력의 길이 모두 닫혀야 돌아옵니다. 명령이 뒤에 남긴 프로세스가
    출력을 쥐고 있으면 그 프로세스가 끝날 때까지 붙잡히므로, 종료 코드가 생겼는지를 직접 살펴봅니다.
    """
    # asyncio에는 프로세스가 끝났을 때만 알려 주는 공개된 신호가 없어 짧은 간격으로 살펴봅니다.
    while process.returncode is None:  # noqa: ASYNC110
        await asyncio.sleep(_EXIT_POLL_SECONDS)


async def _collect(stream: asyncio.StreamReader, capture: _Capture) -> None:
    """출력이 끝날 때까지 읽어 그릇에 넣습니다."""
    while chunk := await stream.read(_READ_BYTES):
        capture.feed(chunk)


def _kill_tree(pid: int) -> None:
    """명령과 그 명령이 띄운 프로세스를 모두 끝냅니다. 이미 끝난 것은 건너뜁니다."""
    try:
        parent = psutil.Process(pid)
        family = [*parent.children(recursive=True), parent]
    except psutil.Error:
        return
    for process in family:
        with contextlib.suppress(psutil.Error):
            process.kill()


def _clean_environment() -> dict[str, str]:
    """명령에 넘길 환경변수. 프라이데이의 설정과 비밀 값은 뺍니다."""
    return {
        name: value
        for name, value in os.environ.items()
        if not name.upper().startswith(_HIDDEN_ENVIRONMENT_PREFIX)
    }


def _spawn_options() -> dict[str, int | bool]:
    """명령을 따로 묶어 띄우는 운영체제별 선택. Windows에서는 창을 띄우지 않습니다."""
    if sys.platform == "win32":
        return {"creationflags": subprocess.CREATE_NO_WINDOW}
    else:
        return {"start_new_session": True}


class SubprocessShellRunner:
    """운영체제의 셸에 명령을 넘겨 돌리는 구현."""

    def __init__(self, *, home: Path | None = None, shell: Shell | None = None) -> None:
        """
        @param home: 사용자 폴더. 비우면 운영체제가 알려 주는 곳
        @param shell: 명령을 넘길 셸. 비우면 이 운영체제의 셸을 찾습니다.
        """
        self._home = (home or Path.home()).resolve()
        self._shell = shell or find_shell()

    def _folder(self, text: str | None) -> Path:
        """명령을 돌릴 폴더를 정합니다."""
        if text is None:
            return self._home
        cleaned = text.strip()
        is_home = cleaned == _HOME_MARK
        if is_home or cleaned.startswith(tuple(_HOME_MARK + mark for mark in _SEPARATORS)):
            cleaned = str(self._home) + cleaned[len(_HOME_MARK) :]
        folder = Path(cleaned)
        if not folder.is_absolute():
            raise ControlError(ControlErrorCode.INVALID_ARGUMENTS, _NOT_ABSOLUTE.format(path=text))
        if not folder.is_dir():
            raise ControlError(ControlErrorCode.FAILED, _NOT_FOLDER.format(path=folder))
        return folder

    async def run(self, arguments: ShellRunArguments) -> ShellRunData:
        """명령을 돌리고 끝날 때까지 기다려 출력과 종료 코드를 돌려줍니다."""
        if self._shell is None:
            raise ControlError(ControlErrorCode.FAILED, _NO_SHELL)
        folder = await asyncio.to_thread(self._folder, arguments.working_directory)

        # 1) 명령을 띄웁니다. 입력은 주지 않고, 프라이데이의 환경변수는 넘기지 않습니다.
        started = time.monotonic()
        try:
            process = await asyncio.create_subprocess_exec(
                *self._shell.argv(arguments.command),
                cwd=folder,
                env=_clean_environment(),
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                **_spawn_options(),  # type: ignore[arg-type]
            )
        except OSError as error:
            reason = error.strerror or type(error).__name__
            raise ControlError(
                ControlErrorCode.FAILED, _NOT_STARTED.format(reason=reason)
            ) from error
        assert process.stdout is not None  # noqa: S101 - PIPE로 띄웠습니다.
        assert process.stderr is not None  # noqa: S101
        stdout, stderr = _Capture(), _Capture()
        readers = [
            asyncio.create_task(_collect(process.stdout, stdout)),
            asyncio.create_task(_collect(process.stderr, stderr)),
        ]

        # 2) 끝나기를 기다립니다. 시간이 지나면 끝내고 그때까지의 출력을 돌려줍니다.
        is_timed_out = False
        try:
            try:
                async with asyncio.timeout(arguments.seconds):
                    await _wait_exit(process)
            except TimeoutError:
                is_timed_out = True
                _kill_tree(process.pid)
                await _wait_exit(process)
            # 3) 남은 출력을 마저 읽습니다. 뒤에 남긴 프로세스가 출력을 쥐고 있으면 기다리지 않습니다.
            await asyncio.wait(readers, timeout=_DRAIN_SECONDS)
        finally:
            # 그만두라는 요청을 받았거나 오류가 났으면 명령과 그 자식들을 끝냅니다.
            if process.returncode is None:
                _kill_tree(process.pid)
            for reader in readers:
                reader.cancel()

        stdout_text, is_stdout_cut = stdout.text()
        stderr_text, is_stderr_cut = stderr.text()
        return ShellRunData(
            shell_name=self._shell.name,
            working_directory=str(folder),
            exit_code=None if is_timed_out else process.returncode,
            stdout=stdout_text,
            stderr=stderr_text,
            is_output_cut=is_stdout_cut or is_stderr_cut,
            is_timed_out=is_timed_out,
            seconds=round(time.monotonic() - started, 2),
        )
