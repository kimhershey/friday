"""
@file context.py
@description 설치 파일 만들기 — 빌드의 단계들이 함께 쓰는 것(위치, 실행기, 알림)을 묶습니다.
@module deploy.package.context
"""

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

from deploy.package.download import PackageBuildError
from deploy.package.layout import PackageLayout
from shared.system.commands import CommandRunner

# npm, uv, 컴파일러는 오래 걸릴 수 있어 넉넉히 기다립니다.
_LONG_TIMEOUT_SECONDS = 3600.0


@dataclass(frozen=True)
class BuildContext:
    """
    빌드 한 번의 환경.

    @param repo_root: 저장소 루트
    @param layout: 만들고 있는 런타임 패키지의 폴더들
    @param work_dir: 내려받은 파일과 중간 산출물을 두는 폴더
    @param output_dir: 설치 파일이 놓이는 폴더
    @param version: 판 번호(예: 0.1.0)
    @param runner: 바깥 프로그램을 부르는 실행기
    @param say: 진행을 한 줄씩 알리는 함수
    """

    repo_root: Path
    layout: PackageLayout
    work_dir: Path
    output_dir: Path
    version: str
    runner: CommandRunner
    say: Callable[[str], None]

    def require_program(self, name: str) -> str:
        """
        PATH에서 프로그램을 찾습니다.

        @param name: 프로그램의 이름
        @returns: 프로그램의 위치
        @raises PackageBuildError: 찾지 못했을 때
        """
        found = self.runner.find(name)
        if found is None:
            raise PackageBuildError(f"{name}을 찾지 못했습니다. 설치한 뒤 다시 실행하세요.")
        return found

    async def run(
        self,
        argv: Sequence[str],
        *,
        cwd: Path | None = None,
        env: Mapping[str, str] | None = None,
    ) -> str:
        """
        바깥 프로그램을 부르고, 실패하면 출력의 끝을 담아 멈춥니다.

        @param argv: 프로그램과 인자
        @param cwd: 일할 폴더
        @param env: 더할 환경변수
        @returns: 프로그램의 출력
        @raises PackageBuildError: 0이 아닌 부호로 끝났을 때
        """
        result = await self.runner.run(
            argv, cwd=cwd, env=env, timeout_seconds=_LONG_TIMEOUT_SECONDS
        )
        if not result.succeeded:
            program = Path(argv[0]).name
            raise PackageBuildError(f"{program}이 실패했습니다.\n{result.tail(lines=30)}")
        return result.output
