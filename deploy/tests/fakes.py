"""
@file fakes.py
@description 설치 단계의 테스트가 함께 쓰는 가짜 실행기입니다. 바깥 프로그램을 띄우지 않습니다.
@module deploy.tests.fakes
"""

from collections.abc import Callable, Mapping, Sequence
from pathlib import Path

from shared.system.commands import CommandResult

Answer = Callable[[Sequence[str]], CommandResult]


class FakeRunner:
    """
    부른 명령을 적어 두고, 정해 둔 결과를 돌려주는 실행기.

    @param programs: 이름으로 찾는 프로그램의 위치. 없는 이름은 찾지 못한 것으로 답합니다.
    @param answer: 명령을 받아 결과를 정하는 함수. 주지 않으면 늘 성공합니다.
    """

    def __init__(
        self, programs: Mapping[str, str] | None = None, answer: Answer | None = None
    ) -> None:
        self._programs = dict(programs or {})
        self._answer = answer
        self.calls: list[list[str]] = []
        self.cwds: list[Path | None] = []
        self.quiet_calls: list[list[str]] = []

    def find(self, name: str) -> str | None:
        return self._programs.get(name)

    async def run(
        self,
        argv: Sequence[str],
        *,
        cwd: Path | None = None,
        env: Mapping[str, str] | None = None,
        timeout_seconds: float = 60.0,
    ) -> CommandResult:
        self.calls.append(list(argv))
        self.cwds.append(cwd)
        if self._answer is None:
            return CommandResult(exit_code=0, output="")
        return self._answer(argv)

    async def run_without_output(
        self,
        argv: Sequence[str],
        *,
        cwd: Path | None = None,
        env: Mapping[str, str] | None = None,
        timeout_seconds: float = 60.0,
    ) -> CommandResult:
        # 출력을 받지 않는 부름도 같은 자리에 적습니다. 출력은 늘 비어 있습니다.
        result = await self.run(argv, cwd=cwd, env=env, timeout_seconds=timeout_seconds)
        self.quiet_calls.append(list(argv))
        return CommandResult(exit_code=result.exit_code, output="")


def ok(output: str = "") -> CommandResult:
    """성공한 결과를 만듭니다."""
    return CommandResult(exit_code=0, output=output)


def failed(output: str = "", exit_code: int = 1) -> CommandResult:
    """실패한 결과를 만듭니다."""
    return CommandResult(exit_code=exit_code, output=output)
