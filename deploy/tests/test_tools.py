"""
@file test_tools.py
@description 준비물, Chrome, 추론 서버를 확인하는 단계를 확인합니다(DEP-INST-01).
@module deploy.tests.test_tools
"""

from collections.abc import Sequence
from pathlib import Path

from deploy.step import StepStatus
from deploy.steps.tools import ChromeStep, InferenceServerStep, RequiredToolsStep
from deploy.tests.fakes import FakeRunner, ok
from shared.system.commands import CommandResult

_ALL_PROGRAMS = {
    "node": "/bin/node",
    "npm": "/bin/npm",
    "pg_dump": "/bin/pg_dump",
    "pg_restore": "/bin/pg_restore",
}


def _node(version: str) -> FakeRunner:
    def _answer(argv: Sequence[str]) -> CommandResult:
        return ok(f"{version}\n")

    return FakeRunner(_ALL_PROGRAMS, _answer)


def _tools(runner: FakeRunner, python_version: tuple[int, int] = (3, 12)) -> RequiredToolsStep:
    return RequiredToolsStep(
        runner=runner,
        dump_programs=lambda: ["pg_dump", "pg_restore"],
        python_version=python_version,
    )


async def test_everything_present_passes() -> None:
    runner = _node("v22.11.0")

    result = await _tools(runner).check()

    assert result.status is StepStatus.OK
    assert runner.calls == [["/bin/node", "--version"]]


async def test_old_node_and_old_python_are_reported() -> None:
    result = await _tools(_node("v20.9.0"), python_version=(3, 11)).check()

    assert result.status is StepStatus.ACTION
    assert "Python 3.12" in result.detail
    assert "v20.9.0" in result.detail
    assert result.hints


async def test_missing_programs_are_named_and_nothing_is_installed() -> None:
    runner = FakeRunner({"node": "/bin/node"}, lambda argv: ok("v22.1.0"))

    result = await _tools(runner).apply()

    assert result.status is StepStatus.ACTION
    assert "npm" in result.detail
    assert "pg_dump" in result.detail
    assert "pg_restore" in result.detail
    # 확인만 하고 아무것도 깔지 않습니다.
    assert runner.calls == [["/bin/node", "--version"]]


async def test_chrome_is_found_on_the_path() -> None:
    step = ChromeStep(
        runner=FakeRunner({"google-chrome": "/usr/bin/google-chrome"}),
        configured_path=lambda: None,
        environment={},
    )

    result = await step.check()

    assert result.status is StepStatus.OK
    assert result.detail == "/usr/bin/google-chrome"


async def test_chrome_is_found_in_the_windows_default_place(tmp_path: Path) -> None:
    chrome = tmp_path / "Google" / "Chrome" / "Application" / "chrome.exe"
    chrome.parent.mkdir(parents=True)
    chrome.write_bytes(b"")
    step = ChromeStep(
        runner=FakeRunner(),
        configured_path=lambda: None,
        environment={"PROGRAMFILES": str(tmp_path)},
    )

    assert (await step.check()).status is StepStatus.OK


async def test_a_configured_chrome_path_that_does_not_exist_is_reported(tmp_path: Path) -> None:
    step = ChromeStep(
        runner=FakeRunner({"chrome": "/bin/chrome"}),
        configured_path=lambda: tmp_path / "none.exe",
        environment={},
    )

    result = await step.check()

    assert result.status is StepStatus.ACTION
    assert "FRIDAY_BROWSER_CHROME_PATH" in result.detail


async def test_missing_chrome_is_a_choice_not_a_blocker() -> None:
    step = ChromeStep(runner=FakeRunner(), configured_path=lambda: None, environment={})

    assert step.optional
    assert (await step.apply()).status is StepStatus.ACTION


async def test_inference_server_path_must_be_set_and_exist(tmp_path: Path) -> None:
    server = tmp_path / "llama-server"
    server.write_bytes(b"")

    unset = await InferenceServerStep(configured_path=lambda: None).check()
    gone = await InferenceServerStep(configured_path=lambda: tmp_path / "none").check()
    present = await InferenceServerStep(configured_path=lambda: server).check()

    assert unset.status is StepStatus.ACTION
    assert "FRIDAY_ENGINE_LLAMA_SERVER_PATH" in unset.hints[0]
    assert gone.status is StepStatus.ACTION
    assert present.status is StepStatus.OK
