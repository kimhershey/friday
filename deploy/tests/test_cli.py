"""
@file test_cli.py
@description 설치 명령의 진입점과, Windows에서 그것을 부르는 스크립트를 확인합니다(NF-21, PRE-14).
@module deploy.tests.test_cli
"""

import codecs

import pytest

from deploy.__main__ import main
from deploy.catalog import InstallOptions, build_steps
from deploy.postgres_admin import PostgresAdmin
from deploy.tests.fakes import FakeRunner
from shared.config.paths import PROJECT_ROOT

_BOOTSTRAP = PROJECT_ROOT / "deploy" / "windows" / "install.ps1"
_REQUIRED = ["tools", "env", "web", "database", "storage"]
_CHOICES = ["chrome", "engine", "speech-models", "voice-model", "autostart", "power"]


def _steps() -> list[tuple[str, bool]]:
    options = InstallOptions(
        project_root=PROJECT_ROOT,
        admin_user="postgres",
        reset_db_password=False,
        ask_admin_password=lambda admin_user: None,
    )
    steps = build_steps(options, runner=FakeRunner(), admin=PostgresAdmin())
    return [(step.id, step.optional) for step in steps]


def test_catalog_lists_required_steps_before_the_choices() -> None:
    steps = _steps()

    assert [step_id for step_id, optional in steps if not optional] == _REQUIRED
    assert [step_id for step_id, optional in steps if optional] == _CHOICES
    # 꼭 있어야 하는 단계가 앞에 와서, 고를 수 있는 항목이 그 결과를 쓸 수 있습니다.
    assert [step_id for step_id, _ in steps] == _REQUIRED + _CHOICES


def test_list_command_shows_every_step(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["list"]) == 0

    shown = capsys.readouterr().out
    for step_id in _REQUIRED + _CHOICES:
        assert step_id in shown


def test_an_unknown_step_to_skip_stops_before_anything_runs(
    capsys: pytest.CaptureFixture[str],
) -> None:
    assert main(["install", "--skip", "powr"]) == 1

    assert "powr" in capsys.readouterr().out


def test_bootstrap_script_is_readable_by_windows_powershell() -> None:
    raw = _BOOTSTRAP.read_bytes()

    # Windows PowerShell 5.1은 BOM이 없으면 한글이 든 UTF-8 파일을 제대로 읽지 못합니다.
    assert raw.startswith(codecs.BOM_UTF8)
    text = raw.decode("utf-8-sig")
    assert '"-m", "deploy"' in text
    assert "uv sync --locked --no-dev" in text
