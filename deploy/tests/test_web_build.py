"""
@file test_web_build.py
@description 웹 화면의 의존성을 설치하고 빌드하는 단계를 확인합니다(DEP-INST-01).
@module deploy.tests.test_web_build
"""

import os
from collections.abc import Sequence
from pathlib import Path

from deploy.step import StepStatus
from deploy.steps.web_build import WebBuildStep
from deploy.tests.fakes import FakeRunner, failed, ok
from shared.system.commands import CommandResult

_NPM = {"npm": "/bin/npm"}


def _web(tmp_path: Path, *, modules: bool, built: bool) -> Path:
    """웹 프로젝트의 모양을 흉내 낸 폴더를 만듭니다. 파일의 시각은 만든 순서대로 1초씩 늦습니다."""
    web = tmp_path / "web"
    (web / "src").mkdir(parents=True)
    _touch(web / "package-lock.json", 100)
    _touch(web / "src" / "page.tsx", 200)
    if modules:
        (web / "node_modules").mkdir()
        os.utime(web / "node_modules", (300, 300))
    if built:
        (web / ".next").mkdir()
        _touch(web / ".next" / "BUILD_ID", 400)
    return web


def _touch(path: Path, at: float) -> None:
    path.write_text("x", encoding="utf-8")
    os.utime(path, (at, at))


async def test_a_fresh_build_passes(tmp_path: Path) -> None:
    step = WebBuildStep(runner=FakeRunner(_NPM), web_dir=_web(tmp_path, modules=True, built=True))

    assert (await step.check()).status is StepStatus.OK


async def test_a_source_newer_than_the_build_needs_a_rebuild(tmp_path: Path) -> None:
    web = _web(tmp_path, modules=True, built=True)
    _touch(web / "src" / "page.tsx", 500)
    runner = FakeRunner(_NPM)
    step = WebBuildStep(runner=runner, web_dir=web)

    assert (await step.check()).status is StepStatus.ACTION
    result = await step.apply()

    assert result.status is StepStatus.DONE
    # 의존성은 그대로이므로 빌드만 합니다.
    assert runner.calls == [["/bin/npm", "run", "build"]]
    assert runner.cwds == [web]


async def test_a_new_pc_installs_dependencies_then_builds(tmp_path: Path) -> None:
    web = _web(tmp_path, modules=False, built=False)
    runner = FakeRunner(_NPM)
    step = WebBuildStep(runner=runner, web_dir=web)

    assert (await step.check()).status is StepStatus.ACTION
    result = await step.apply()

    assert result.status is StepStatus.DONE
    assert runner.calls == [["/bin/npm", "ci"], ["/bin/npm", "run", "build"]]


async def test_a_changed_lock_file_reinstalls_dependencies(tmp_path: Path) -> None:
    web = _web(tmp_path, modules=True, built=True)
    _touch(web / "package-lock.json", 500)
    runner = FakeRunner(_NPM)

    await WebBuildStep(runner=runner, web_dir=web).apply()

    assert runner.calls[0] == ["/bin/npm", "ci"]


async def test_a_failed_build_shows_the_end_of_the_output(tmp_path: Path) -> None:
    def _answer(argv: Sequence[str]) -> CommandResult:
        return failed("줄 1\n형식 오류: page.tsx") if "build" in argv else ok()

    web = _web(tmp_path, modules=False, built=False)
    runner = FakeRunner(_NPM, _answer)

    result = await WebBuildStep(runner=runner, web_dir=web).apply()

    assert result.status is StepStatus.FAILED
    assert "형식 오류: page.tsx" in result.detail


async def test_missing_npm_fails_without_running_anything(tmp_path: Path) -> None:
    runner = FakeRunner()
    web = _web(tmp_path, modules=False, built=False)

    result = await WebBuildStep(runner=runner, web_dir=web).apply()

    assert result.status is StepStatus.FAILED
    assert runner.calls == []
