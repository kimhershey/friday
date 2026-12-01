"""
@file verify.py
@description 자동 검증(NF-18)을 한 번에 돌립니다. 저장소 루트에서 `uv run python scripts/verify.py`로 부릅니다.
@module scripts.verify

파이썬은 형식, lint, type-check, test를, 웹은 lint, type-check, test, build를 돌립니다.
하나가 실패해도 나머지를 끝까지 돌리고, 마지막에 무엇이 실패했는지 모아 보여 줍니다.
"""

import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
WEB_DIR = PROJECT_ROOT / "web"


@dataclass(frozen=True)
class Check:
    """
    검증 한 가지.

    @param name: 결과에 보여 줄 이름
    @param command: 실행할 명령
    @param working_dir: 명령을 돌릴 위치
    """

    name: str
    command: tuple[str, ...]
    working_dir: Path


def _python_checks() -> list[Check]:
    """파이썬 쪽 검증 목록을 만듭니다. 지금 실행 중인 Python의 도구를 씁니다."""
    python = sys.executable
    return [
        Check("python format", (python, "-m", "ruff", "format", "--check", "."), PROJECT_ROOT),
        Check("python lint", (python, "-m", "ruff", "check", "."), PROJECT_ROOT),
        Check("python type-check", (python, "-m", "mypy"), PROJECT_ROOT),
        Check("python test", (python, "-m", "pytest", "-q"), PROJECT_ROOT),
    ]


def _web_checks() -> list[Check]:
    """웹 쪽 검증 목록을 만듭니다. npm을 찾지 못하면 빈 목록입니다."""
    npm = shutil.which("npm")
    if npm is None:
        return []
    return [
        Check("web lint", (npm, "run", "lint"), WEB_DIR),
        Check("web type-check", (npm, "run", "type-check"), WEB_DIR),
        Check("web test", (npm, "test"), WEB_DIR),
        Check("web build", (npm, "run", "build"), WEB_DIR),
    ]


def _run(check: Check) -> bool:
    """
    검증 하나를 돌립니다.

    @param check: 돌릴 검증
    @returns: 성공하면 True
    """
    sys.stdout.write(f"\n=== {check.name} ===\n")
    sys.stdout.flush()
    # 명령은 이 파일에 적힌 고정 값이고 셸을 거치지 않습니다.
    completed = subprocess.run(check.command, cwd=check.working_dir, check=False)  # noqa: S603
    return completed.returncode == 0


def main() -> int:
    """
    모든 검증을 돌리고 결과를 요약합니다.

    @returns: 모두 성공하면 0, 하나라도 실패하면 1
    """
    # 1) 돌릴 검증을 모읍니다. 웹 도구가 없으면 실패로 셉니다.
    checks = _python_checks()
    web_checks = _web_checks()
    failed: list[str] = []
    if not web_checks:
        failed.append("web (npm을 찾지 못함)")
    checks.extend(web_checks)

    # 2) 하나씩 돌리고 실패한 것을 모읍니다.
    for check in checks:
        if not _run(check):
            failed.append(check.name)

    # 3) 결과를 요약합니다.
    sys.stdout.write("\n=== 결과 ===\n")
    if failed:
        sys.stdout.write(f"실패: {', '.join(failed)}\n")
        return 1
    sys.stdout.write(f"모두 통과 ({len(checks)}가지)\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
