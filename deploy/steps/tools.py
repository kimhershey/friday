"""
@file tools.py
@description 설치(DEP-INST-01) — 먼저 깔려 있어야 하는 프로그램(Node.js, PostgreSQL의 도구, Chrome, 추론 서버)을 확인하는 단계입니다.
@module deploy.steps.tools

이 단계들은 확인만 합니다. 없는 프로그램을 대신 깔지 않고, 무엇을 깔아야 하는지 알려 줍니다.
"""

import re
import sys
from collections.abc import Callable, Sequence
from pathlib import Path

from deploy.commands import CommandRunner
from deploy.step import StepResult, StepStatus

_MINIMUM_PYTHON = (3, 12)
_MINIMUM_NODE_MAJOR = 22
_NODE_VERSION = re.compile(r"v(\d+)\.")
_INSTALL_GUIDE = "docs/install.md의 '준비물'을 보고 설치한 뒤 다시 실행하세요."

# Chrome을 찾아볼 이름과 자리. 자리는 Windows의 기본 설치 위치입니다.
_CHROME_NAMES = ("chrome", "google-chrome", "google-chrome-stable")
_CHROME_WINDOWS_PARTS = ("Google", "Chrome", "Application", "chrome.exe")
_CHROME_ROOT_VARIABLES = ("PROGRAMFILES", "PROGRAMFILES(X86)", "LOCALAPPDATA")


class RequiredToolsStep:
    """
    꼭 있어야 하는 프로그램을 확인하는 단계.

    @param runner: 바깥 프로그램을 찾고 부르는 실행기
    @param dump_programs: 백업에 쓰는 pg_dump와 pg_restore의 이름이나 위치를 주는 함수
    @param python_version: 지금 Python의 판 번호. 테스트에서 바꿉니다.
    """

    id = "tools"
    title = "준비물(Python, Node.js, PostgreSQL의 도구)"
    optional = False

    def __init__(
        self,
        *,
        runner: CommandRunner,
        dump_programs: Callable[[], Sequence[str]],
        python_version: tuple[int, int] = (sys.version_info.major, sys.version_info.minor),
    ) -> None:
        self._runner = runner
        self._dump_programs = dump_programs
        self._python_version = python_version

    async def check(self) -> StepResult:
        """프로그램이 있고 판 번호가 맞는지 봅니다."""
        problems: list[str] = []

        # 1) Python
        if self._python_version < _MINIMUM_PYTHON:
            found = ".".join(str(part) for part in self._python_version)
            problems.append(f"Python 3.12 이상이 필요합니다(지금 {found}).")

        # 2) Node.js와 npm
        problems.extend(await self._node_problems())

        # 3) 백업과 복원에 쓰는 PostgreSQL의 도구
        for program in self._dump_programs():
            if self._runner.find(program) is None:
                problems.append(f"{program}을 찾지 못했습니다(PostgreSQL의 bin 폴더).")

        if problems:
            return StepResult(StepStatus.ACTION, " ".join(problems), hints=(_INSTALL_GUIDE,))
        return StepResult(StepStatus.OK, "모두 있습니다.")

    async def apply(self) -> StepResult:
        """대신 깔지 않습니다. 확인한 결과를 그대로 돌려줍니다."""
        return await self.check()

    async def _node_problems(self) -> list[str]:
        """Node.js와 npm에서 모자란 것을 찾습니다."""
        node_path = self._runner.find("node")
        if node_path is None:
            return ["Node.js 22 이상을 찾지 못했습니다."]

        problems: list[str] = []
        version = await self._runner.run([node_path, "--version"])
        match = _NODE_VERSION.search(version.output)
        if match is None or int(match.group(1)) < _MINIMUM_NODE_MAJOR:
            found = version.output.strip() or "알 수 없음"
            problems.append(f"Node.js 22 이상이 필요합니다(지금 {found}).")
        if self._runner.find("npm") is None:
            problems.append("npm을 찾지 못했습니다.")
        return problems


class ChromeStep:
    """
    웹 검색과 사이트 조작에 쓰는 Chrome이 있는지 확인하는 단계.

    @param runner: 바깥 프로그램을 찾는 실행기
    @param configured_path: `.env`에 적어 둔 Chrome의 위치를 주는 함수. 적지 않았으면 None
    @param environment: 환경변수. Windows의 기본 설치 위치를 찾을 때 씁니다.
    """

    id = "chrome"
    title = "Chrome(웹 검색과 사이트 열기)"
    optional = True

    def __init__(
        self,
        *,
        runner: CommandRunner,
        configured_path: Callable[[], Path | None],
        environment: dict[str, str],
    ) -> None:
        self._runner = runner
        self._configured_path = configured_path
        self._environment = environment

    async def check(self) -> StepResult:
        """적어 둔 위치, PATH, Windows의 기본 설치 위치 순으로 찾습니다."""
        configured = self._configured_path()
        if configured is not None:
            if configured.is_file():
                return StepResult(StepStatus.OK, f"{configured}")
            return StepResult(
                StepStatus.ACTION,
                f"FRIDAY_BROWSER_CHROME_PATH의 파일이 없습니다: {configured}",
            )

        found = self._find_installed()
        if found is not None:
            return StepResult(StepStatus.OK, found)
        return StepResult(
            StepStatus.ACTION,
            "Chrome을 찾지 못했습니다. 없으면 웹 검색과 사이트 열기를 쓸 수 없습니다.",
            hints=("Chrome을 설치하거나 .env의 FRIDAY_BROWSER_CHROME_PATH에 위치를 적으세요.",),
        )

    async def apply(self) -> StepResult:
        """대신 깔지 않습니다."""
        return await self.check()

    def _find_installed(self) -> str | None:
        """PATH와 Windows의 기본 설치 위치에서 Chrome을 찾습니다."""
        for name in _CHROME_NAMES:
            path = self._runner.find(name)
            if path is not None:
                return path
        for variable in _CHROME_ROOT_VARIABLES:
            root = self._environment.get(variable)
            if not root:
                continue
            candidate = Path(root).joinpath(*_CHROME_WINDOWS_PARTS)
            if candidate.is_file():
                return str(candidate)
        return None


class InferenceServerStep:
    """
    추론 서버(llama.cpp의 llama-server)의 위치가 적혀 있는지 확인하는 단계.

    @param configured_path: `.env`의 FRIDAY_ENGINE_LLAMA_SERVER_PATH를 주는 함수
    """

    id = "engine"
    title = "추론 서버(llama-server)"
    optional = True

    def __init__(self, *, configured_path: Callable[[], Path | None]) -> None:
        self._configured_path = configured_path

    async def check(self) -> StepResult:
        """위치가 적혀 있고 그 파일이 있는지 봅니다."""
        configured = self._configured_path()
        if configured is None:
            return StepResult(
                StepStatus.ACTION,
                "추론 서버의 위치가 적혀 있지 않습니다. 없으면 모델을 가져오거나 대화할 수 없습니다.",
                hints=(
                    "llama.cpp의 llama-server를 받아 .env의 FRIDAY_ENGINE_LLAMA_SERVER_PATH에 위치를 적으세요.",
                ),
            )
        if not configured.is_file():
            return StepResult(
                StepStatus.ACTION,
                f"FRIDAY_ENGINE_LLAMA_SERVER_PATH의 파일이 없습니다: {configured}",
            )
        return StepResult(StepStatus.OK, f"{configured}")

    async def apply(self) -> StepResult:
        """대신 받지 않습니다."""
        return await self.check()
