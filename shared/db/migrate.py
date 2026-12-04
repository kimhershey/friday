"""
@file migrate.py
@description DB(CMN-DB-03) — 변경 이력 실행기. 묶음별 가지를 한 번에 적용하거나 새 이력을 만듭니다.
@module shared.db.migrate

사용법(저장소 루트에서):
    python -m shared.db.migrate upgrade
    python -m shared.db.migrate current
    python -m shared.db.migrate revision --bundle settings -m "설명"
"""

import argparse
import sys
from collections.abc import Sequence

from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy.engine import URL

from shared.config.settings import DatabaseSettings
from shared.db.bundles import MIGRATIONS_DIR, TABLE_BUNDLES, get_bundle
from shared.logging.redaction import register_secret


def build_alembic_config(database_url: URL | str) -> Config:
    """
    등록된 테이블 묶음을 모두 아는 Alembic 설정을 만듭니다.

    @param database_url: 적용할 DB의 접속 URL
    @returns: Alembic 설정
    """
    config = Config()
    config.set_main_option("script_location", str(MIGRATIONS_DIR))
    config.set_main_option("path_separator", "os")
    version_locations = [str(bundle.versions_dir) for bundle in TABLE_BUNDLES]
    config.set_main_option("version_locations", _join_paths(version_locations))
    # 접속 URL은 글자로 바꾸지 않고 그대로 넘겨 비밀번호가 설정 파일이나 로그에 남지 않게 합니다.
    config.attributes["database_url"] = database_url
    return config


def _join_paths(paths: Sequence[str]) -> str:
    """Alembic의 path_separator=os 규칙에 맞게 위치를 잇습니다."""
    separator = ";" if sys.platform == "win32" else ":"
    return separator.join(paths)


def upgrade_all(database_url: URL | str) -> None:
    """
    모든 묶음의 변경 이력을 끝까지 적용합니다.

    @param database_url: 적용할 DB의 접속 URL
    """
    command.upgrade(build_alembic_config(database_url), "heads")


def script_heads() -> list[str]:
    """
    저장소의 변경 이력이 가리키는 끝들을 읽습니다. DB에 접속하지 않습니다.

    @returns: 묶음마다 하나씩인 이력 번호. DB에 적용된 이력과 같으면 최신입니다.
    """
    script = ScriptDirectory.from_config(build_alembic_config(""))
    return sorted(script.get_heads())


def downgrade_bundle(database_url: URL | str, bundle_name: str) -> None:
    """
    묶음 하나의 변경 이력을 처음으로 되돌립니다.

    @param database_url: 적용할 DB의 접속 URL
    @param bundle_name: 되돌릴 묶음 이름
    """
    bundle = get_bundle(bundle_name)
    command.downgrade(build_alembic_config(database_url), f"{bundle.name}@base")


def _parse_arguments(argv: Sequence[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="프라이데이 DB 변경 이력 실행기")
    subparsers = parser.add_subparsers(dest="action", required=True)
    subparsers.add_parser("upgrade", help="모든 묶음을 최신으로 올립니다")
    subparsers.add_parser("current", help="지금 적용된 이력을 보여 줍니다")
    revision_parser = subparsers.add_parser("revision", help="묶음에 새 변경 이력을 만듭니다")
    revision_parser.add_argument("--bundle", required=True, help="테이블 묶음 이름")
    revision_parser.add_argument("-m", "--message", required=True, help="변경 설명")
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> None:
    """명령줄 진입점."""
    arguments = _parse_arguments(sys.argv[1:] if argv is None else argv)

    # DB 설정을 읽고 비밀번호를 로그 가리개에 등록합니다.
    settings = DatabaseSettings()
    register_secret(settings.password.get_secret_value())
    config = build_alembic_config(settings.url)

    if arguments.action == "upgrade":
        command.upgrade(config, "heads")
        return

    if arguments.action == "current":
        command.current(config, verbose=True)
        return

    # 새 변경 이력은 묶음의 디렉터리에 만들고 묶음의 가지 끝에 잇습니다.
    bundle = get_bundle(arguments.bundle)
    command.revision(
        config,
        message=arguments.message,
        autogenerate=True,
        head=f"{bundle.name}@head",
        version_path=str(bundle.versions_dir),
    )


if __name__ == "__main__":
    main()
