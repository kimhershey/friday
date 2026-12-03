"""
@file bundles.py
@description DB(CMN-DB-02) — 테이블 묶음의 등록부. 묶음마다 변경 이력을 따로 관리합니다(PRE-07).
@module shared.db.bundles

묶음을 더하는 방법:
1. `shared/db/tables/<묶음>.py`에 테이블을 정의합니다.
2. `shared/db/migrations/versions/<묶음>/`에 첫 변경 이력을 만들고 `branch_labels`에 묶음 이름을 적습니다.
3. 아래 `TABLE_BUNDLES`에 한 줄을 더합니다.
"""

from dataclasses import dataclass
from importlib import import_module
from pathlib import Path

MIGRATIONS_DIR: Path = Path(__file__).resolve().parent / "migrations"


@dataclass(frozen=True)
class TableBundle:
    """
    테이블 묶음 하나.

    @param name: 묶음 이름. 변경 이력의 가지 이름(branch label)과 디렉터리 이름으로 씁니다.
    @param title: 사람이 읽는 이름
    @param tables_module: 테이블 정의가 든 모듈 경로
    """

    name: str
    title: str
    tables_module: str

    @property
    def versions_dir(self) -> Path:
        """이 묶음의 변경 이력 디렉터리."""
        return MIGRATIONS_DIR / "versions" / self.name


# 구현 단계가 올라갈 때마다 묶음을 더합니다.
TABLE_BUNDLES: tuple[TableBundle, ...] = (
    TableBundle(name="settings", title="설정", tables_module="shared.db.tables.settings"),
    TableBundle(name="conversations", title="대화", tables_module="shared.db.tables.conversations"),
    TableBundle(name="models", title="모델", tables_module="shared.db.tables.models"),
    TableBundle(name="jobs", title="작업", tables_module="shared.db.tables.jobs"),
    TableBundle(name="tools", title="도구와 승인", tables_module="shared.db.tables.tools"),
    TableBundle(name="schedules", title="예약", tables_module="shared.db.tables.schedules"),
    TableBundle(
        name="feedback", title="피드백과 학습 데이터", tables_module="shared.db.tables.feedback"
    ),
)


def get_bundle(name: str) -> TableBundle:
    """
    이름으로 테이블 묶음을 찾습니다.

    @param name: 묶음 이름
    @returns: 등록된 묶음
    @raises KeyError: 등록되지 않은 이름일 때
    """
    for bundle in TABLE_BUNDLES:
        if bundle.name == name:
            return bundle
    raise KeyError(f"등록되지 않은 테이블 묶음입니다: {name}")


def import_all_tables() -> None:
    """등록된 모든 묶음의 테이블 정의를 불러와 공용 메타데이터에 올립니다."""
    for bundle in TABLE_BUNDLES:
        import_module(bundle.tables_module)
