"""
@file commands.py
@description 공용 기반 — 운영체제의 바깥 프로그램(node, npm, schtasks, powercfg, pg_ctl)을 부르는 한 곳입니다.
@module shared.system.commands

설치 단계(DEP-INST)와 호스트 에이전트의 자동 시작 처리기가 함께 씁니다. 부르는 쪽은 무엇을 부를지만 정하고,
실제로 프로세스를 띄우는 일은 여기서만 합니다(규칙 7).
"""

import asyncio
import locale
import os
import shutil
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

_DEFAULT_TIMEOUT_SECONDS = 60.0


@dataclass(frozen=True)
class CommandResult:
    """
    바깥 프로그램 하나를 부른 결과.

    @param exit_code: 끝난 부호. 프로그램을 띄우지 못했거나 시간이 넘었으면 None
    @param output: 표준 출력과 표준 오류를 합친 글
    """

    exit_code: int | None
    output: str

    @property
    def succeeded(self) -> bool:
        """0으로 끝났는지."""
        return self.exit_code == 0

    def tail(self, lines: int = 8) -> str:
        """출력의 마지막 몇 줄. 실패한 까닭을 보여 줄 때 씁니다."""
        kept = [line for line in self.output.splitlines() if line.strip()]
        return "\n".join(kept[-lines:])


class CommandRunner(Protocol):
    """바깥 프로그램을 찾고 부르는 약속."""

    def find(self, name: str) -> str | None:
        """PATH에서 프로그램을 찾습니다. 없으면 None."""
        ...

    async def run(
        self,
        argv: Sequence[str],
        *,
        cwd: Path | None = None,
        env: Mapping[str, str] | None = None,
        timeout_seconds: float = _DEFAULT_TIMEOUT_SECONDS,
    ) -> CommandResult:
        """프로그램을 부르고 끝날 때까지 기다립니다."""
        ...


class SubprocessRunner:
    """실제로 프로세스를 띄우는 실행기."""

    def find(self, name: str) -> str | None:
        """
        PATH에서 프로그램을 찾습니다. Windows에서는 `.cmd`, `.exe`도 함께 찾습니다.

        @param name: 프로그램의 이름이나 위치
        @returns: 찾은 위치. 없으면 None
        """
        return shutil.which(name)

    async def run(
        self,
        argv: Sequence[str],
        *,
        cwd: Path | None = None,
        env: Mapping[str, str] | None = None,
        timeout_seconds: float = _DEFAULT_TIMEOUT_SECONDS,
    ) -> CommandResult:
        """
        프로그램을 부르고 끝날 때까지 기다립니다. 셸을 거치지 않습니다.

        @param argv: 프로그램과 인자
        @param cwd: 일할 폴더
        @param env: 더할 환경변수. 지금 환경에 덧붙입니다.
        @param timeout_seconds: 기다리는 시간. 넘으면 프로세스를 끝냅니다.
        @returns: 끝난 부호와 출력
        """
        merged_env = None if env is None else {**os.environ, **env}
        try:
            process = await asyncio.create_subprocess_exec(
                *argv,
                cwd=cwd,
                env=merged_env,
                stdin=asyncio.subprocess.DEVNULL,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.STDOUT,
            )
        except OSError as error:
            return CommandResult(exit_code=None, output=f"{argv[0]}: {error}")

        try:
            async with asyncio.timeout(timeout_seconds):
                raw, _ = await process.communicate()
        except TimeoutError:
            process.kill()
            await process.wait()
            return CommandResult(
                exit_code=None, output=f"{timeout_seconds:.0f}초 안에 끝나지 않았습니다."
            )
        return CommandResult(exit_code=process.returncode, output=_decode(raw))

    async def run_without_output(
        self,
        argv: Sequence[str],
        *,
        cwd: Path | None = None,
        env: Mapping[str, str] | None = None,
        timeout_seconds: float = _DEFAULT_TIMEOUT_SECONDS,
    ) -> CommandResult:
        """
        프로그램을 부르고 끝날 때까지 기다리되, 출력은 받지 않고 버립니다.

        뒤에 남는 프로세스를 띄우는 프로그램(`pg_ctl start`)에 씁니다. 출력을 받는 길(파이프)을 주면
        남은 프로세스가 그 길을 쥐고 있어, 부른 쪽이 끝없이 기다리게 되기 때문입니다.

        @param argv: 프로그램과 인자
        @param cwd: 일할 폴더
        @param env: 더할 환경변수. 지금 환경에 덧붙입니다.
        @param timeout_seconds: 기다리는 시간. 넘으면 프로세스를 끝냅니다.
        @returns: 끝난 부호. 출력은 비어 있습니다.
        """
        merged_env = None if env is None else {**os.environ, **env}
        try:
            process = await asyncio.create_subprocess_exec(
                *argv,
                cwd=cwd,
                env=merged_env,
                stdin=asyncio.subprocess.DEVNULL,
                stdout=asyncio.subprocess.DEVNULL,
                stderr=asyncio.subprocess.DEVNULL,
            )
        except OSError as error:
            return CommandResult(exit_code=None, output=f"{argv[0]}: {error}")

        try:
            async with asyncio.timeout(timeout_seconds):
                exit_code = await process.wait()
        except TimeoutError:
            process.kill()
            await process.wait()
            return CommandResult(
                exit_code=None, output=f"{timeout_seconds:.0f}초 안에 끝나지 않았습니다."
            )
        return CommandResult(exit_code=exit_code, output="")


def _decode(raw: bytes) -> str:
    """프로그램의 출력을 글로 바꿉니다. UTF-8이 아니면 이 PC의 기본 인코딩으로 읽습니다."""
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return raw.decode(locale.getpreferredencoding(False), errors="replace")
