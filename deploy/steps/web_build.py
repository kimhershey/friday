"""
@file web_build.py
@description 설치(DEP-INST-01) — 웹 화면의 의존성을 설치하고 빌드하는 단계입니다.
@module deploy.steps.web_build

웹 서버는 빌드한 결과로 뜨므로(`next start`), 소스가 빌드보다 새것이면 다시 빌드합니다.
"""

from pathlib import Path

from deploy.step import StepResult, StepStatus
from shared.system.commands import CommandRunner

_BUILD_MARK = Path(".next") / "BUILD_ID"
_MODULES_DIR = "node_modules"
_LOCK_FILE = "package-lock.json"
# 빌드에 들어가는 것. 이 가운데 하나라도 빌드보다 새것이면 다시 빌드합니다.
_SOURCES = ("src", "public", "package.json", _LOCK_FILE, "next.config.ts")
_INSTALL_TIMEOUT_SECONDS = 1800.0
_BUILD_TIMEOUT_SECONDS = 1800.0
# 이 PC 밖으로 사용 통계를 보내지 않게 합니다(온프레미스).
_ENVIRONMENT = {"NEXT_TELEMETRY_DISABLED": "1"}


def _newest_change(path: Path) -> float:
    """파일이나 폴더 안에서 가장 나중에 바뀐 시각을 찾습니다. 없으면 0."""
    if path.is_file():
        return path.stat().st_mtime
    if not path.is_dir():
        return 0.0
    return max((item.stat().st_mtime for item in path.rglob("*") if item.is_file()), default=0.0)


class WebBuildStep:
    """
    웹 화면을 빌드하는 단계.

    @param runner: 바깥 프로그램을 부르는 실행기
    @param web_dir: 웹 프로젝트의 폴더
    """

    id = "web"
    title = "웹 화면의 의존성과 빌드"
    optional = False

    def __init__(self, *, runner: CommandRunner, web_dir: Path) -> None:
        self._runner = runner
        self._web_dir = web_dir

    async def check(self) -> StepResult:
        """의존성이 깔려 있고, 빌드가 소스보다 새것인지 봅니다."""
        if not self._has_modules():
            return StepResult(StepStatus.ACTION, "웹의 의존성이 설치되어 있지 않습니다.")
        if not self._build_is_fresh():
            return StepResult(StepStatus.ACTION, "웹 화면을 빌드해야 합니다.")
        return StepResult(StepStatus.OK, "빌드가 최신입니다.")

    async def apply(self) -> StepResult:
        """의존성을 설치하고(`npm ci`) 빌드합니다(`npm run build`). 몇 분 걸릴 수 있습니다."""
        npm_path = self._runner.find("npm")
        if npm_path is None:
            return StepResult(StepStatus.FAILED, "npm을 찾지 못했습니다.")

        # 1) 의존성. 잠금 파일이 폴더보다 새것이면 다시 깝니다.
        if not self._has_modules() or self._lock_is_newer():
            installed = await self._runner.run(
                [npm_path, "ci"],
                cwd=self._web_dir,
                env=_ENVIRONMENT,
                timeout_seconds=_INSTALL_TIMEOUT_SECONDS,
            )
            if not installed.succeeded:
                return StepResult(StepStatus.FAILED, f"npm ci가 실패했습니다.\n{installed.tail()}")

        # 2) 빌드
        built = await self._runner.run(
            [npm_path, "run", "build"],
            cwd=self._web_dir,
            env=_ENVIRONMENT,
            timeout_seconds=_BUILD_TIMEOUT_SECONDS,
        )
        if not built.succeeded:
            return StepResult(StepStatus.FAILED, f"빌드가 실패했습니다.\n{built.tail()}")
        return StepResult(StepStatus.DONE, "의존성을 설치하고 빌드했습니다.")

    def _has_modules(self) -> bool:
        return (self._web_dir / _MODULES_DIR).is_dir()

    def _lock_is_newer(self) -> bool:
        """잠금 파일이 의존성 폴더보다 나중에 바뀌었는지 봅니다."""
        lock = self._web_dir / _LOCK_FILE
        modules = self._web_dir / _MODULES_DIR
        return lock.is_file() and lock.stat().st_mtime > modules.stat().st_mtime

    def _build_is_fresh(self) -> bool:
        """빌드가 있고, 빌드에 들어가는 어느 파일보다도 나중에 만들어졌는지 봅니다."""
        mark = self._web_dir / _BUILD_MARK
        if not mark.is_file():
            return False
        built_at = mark.stat().st_mtime
        return all(_newest_change(self._web_dir / source) <= built_at for source in _SOURCES)
