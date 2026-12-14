"""
@file __main__.py
@description 설치(DEP-INST)와 설치 뒤 점검(DEP-RST-02)의 명령줄 진입점입니다(NF-21).
@module deploy.__main__

저장소 루트에서 부릅니다.
    python -m deploy list                 단계의 목록을 봅니다
    python -m deploy install              되어 있지 않은 단계를 맞춥니다
    python -m deploy install --skip autostart,power
    python -m deploy check                바꾸지 않고 보기만 합니다
    python -m deploy prepare              설치 파일로 설치한 프라이데이가 뜨기 전의 준비(설정 파일, 내장 DB, 테이블)

끝난 부호: 0은 꼭 있어야 하는 단계가 모두 풀림, 1은 남은 단계가 있음.
"""

import argparse
import asyncio
import getpass
import os
import sys
from collections.abc import Sequence

from deploy.catalog import InstallOptions, build_runtime_steps, build_steps
from deploy.postgres_admin import PostgresAdmin
from deploy.step import InstallStep, StepReport, StepStatus, is_complete, run_steps
from shared.config.paths import PROJECT_ROOT
from shared.system.commands import SubprocessRunner

_ADMIN_USER_VARIABLE = "FRIDAY_INSTALL_PG_ADMIN_USER"
_ADMIN_PASSWORD_VARIABLE = "FRIDAY_INSTALL_PG_ADMIN_PASSWORD"  # noqa: S105 - 환경변수의 이름입니다.
_DEFAULT_ADMIN_USER = "postgres"
_EXIT_INCOMPLETE = 1

_LABELS = {
    StepStatus.OK: "확인",
    StepStatus.DONE: "완료",
    StepStatus.ACTION: "할 일",
    StepStatus.FAILED: "실패",
    StepStatus.SKIPPED: "건너뜀",
    StepStatus.NOT_RUN: "안 함",
}


def _say(message: str) -> None:
    """사용자에게 한 줄을 보입니다."""
    sys.stdout.write(f"{message}\n")
    sys.stdout.flush()


def _ask_admin_password(admin_user: str) -> str | None:
    """
    PostgreSQL 관리자 계정의 암호를 받습니다. 환경변수에 있으면 그것을 쓰고, 없으면 묻습니다.
    받은 암호는 어디에도 적지 않습니다.

    @param admin_user: 관리자 계정의 이름
    @returns: 암호. 물을 수 없는 자리(입력이 없는 실행)면 None
    """
    from_environment = os.environ.get(_ADMIN_PASSWORD_VARIABLE)
    if from_environment:
        return from_environment
    if not sys.stdin.isatty():
        return None
    return getpass.getpass(f"PostgreSQL 관리자 계정({admin_user})의 암호: ") or None


def _print_report(report: StepReport) -> None:
    """단계 하나의 결과를 보입니다."""
    label = _LABELS[report.result.status]
    choice = " (선택)" if report.optional else ""
    _say(f"[{label}] {report.title}{choice}")
    for line in report.result.detail.splitlines():
        _say(f"    {line}")
    for hint in report.result.hints:
        _say(f"    → {hint}")


def _print_list(steps: Sequence[InstallStep]) -> None:
    """단계의 이름과 제목을 보입니다."""
    for step in steps:
        choice = "선택" if step.optional else "필수"
        _say(f"{step.id:<10} {choice}  {step.title}")


def _split(value: str) -> list[str]:
    """쉼표로 이은 단계의 이름을 나눕니다."""
    return [item.strip() for item in value.split(",") if item.strip()]


def _parse_arguments(argv: Sequence[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="python -m deploy", description="프라이데이 설치와 점검")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("list", help="설치 단계의 목록을 봅니다")
    commands.add_parser("check", help="바꾸지 않고, 설치가 되어 있는지 봅니다")
    commands.add_parser(
        "prepare",
        help="설치 파일로 설치한 프라이데이가 뜨기 전에 설정 파일, 내장 DB, 테이블을 맞춥니다",
    )
    install = commands.add_parser("install", help="되어 있지 않은 단계를 맞춥니다")
    install.add_argument("--skip", default="", help="건너뛸 단계의 이름(쉼표로 이음)")
    install.add_argument(
        "--pg-admin-user",
        default=os.environ.get(_ADMIN_USER_VARIABLE, _DEFAULT_ADMIN_USER),
        help="PostgreSQL 관리자 계정의 이름",
    )
    install.add_argument(
        "--reset-db-password",
        action="store_true",
        help="DB 계정이 이미 있으면 암호를 .env의 값으로 바꿉니다",
    )
    return parser.parse_args(argv)


def _prepare(options: InstallOptions) -> int:
    """
    설치 파일로 설치한 프라이데이가 뜨기 전의 준비를 합니다. 실행 파일이 뜰 때마다 부릅니다.

    @param options: 사용자가 정한 것
    @returns: 끝난 부호. 0은 준비가 끝남, 1은 남은 단계가 있음
    """
    steps = build_runtime_steps(options, runner=SubprocessRunner(), admin=PostgresAdmin())
    reports = asyncio.run(run_steps(steps, apply=True, report=_print_report))
    if not is_complete(reports):
        _say("\n준비가 끝나지 않았습니다. 위의 '할 일'과 '실패'를 확인하세요.")
        return _EXIT_INCOMPLETE
    return 0


def _summarize(reports: Sequence[StepReport], *, applied: bool) -> int:
    """끝난 모습을 한두 줄로 알리고 끝난 부호를 정합니다."""
    open_choices = [
        report.title for report in reports if report.optional and not report.result.is_settled
    ]
    if open_choices:
        _say(f"\n선택 항목 가운데 남은 것: {', '.join(open_choices)}")

    if not is_complete(reports):
        _say("\n끝나지 않은 단계가 있습니다. 위의 '할 일'과 '실패'를 풀고 다시 실행하세요.")
        return _EXIT_INCOMPLETE
    if applied:
        _say("\n설치를 마쳤습니다. 시작하려면: uv run python -m scheduler")
    else:
        _say("\n꼭 있어야 하는 것은 모두 되어 있습니다.")
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    """
    명령줄 진입점.

    @returns: 끝난 부호. 0은 꼭 있어야 하는 단계가 모두 풀림, 1은 남은 단계가 있음
    """
    arguments = _parse_arguments(sys.argv[1:] if argv is None else argv)
    is_install = arguments.command == "install"
    options = InstallOptions(
        project_root=PROJECT_ROOT,
        admin_user=arguments.pg_admin_user if is_install else _DEFAULT_ADMIN_USER,
        reset_db_password=arguments.reset_db_password if is_install else False,
        ask_admin_password=_ask_admin_password,
        say=_say,
    )
    if arguments.command == "prepare":
        return _prepare(options)
    steps = build_steps(options, runner=SubprocessRunner(), admin=PostgresAdmin())

    if arguments.command == "list":
        _print_list(steps)
        return 0

    # 모르는 이름을 건너뛰라고 하면, 잘못 적은 것일 수 있으므로 멈춥니다.
    skipped = _split(arguments.skip) if is_install else []
    unknown = sorted(set(skipped) - {step.id for step in steps})
    if unknown:
        _say(f"모르는 단계입니다: {', '.join(unknown)}. 목록은 python -m deploy list로 봅니다.")
        return _EXIT_INCOMPLETE

    reports = asyncio.run(run_steps(steps, apply=is_install, skipped=skipped, report=_print_report))
    return _summarize(reports, applied=is_install)


if __name__ == "__main__":
    sys.exit(main())
