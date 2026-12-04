"""
@file schema_repository.py
@description DB(CMN-DB-17) — DB에 지금 적용된 변경 이력과, 테이블이 있는지를 읽습니다. 백업과 복원이 씁니다(NF-19).
@module shared.db.repositories.schema_repository
"""

from sqlalchemy import text
from sqlalchemy.exc import ProgrammingError
from sqlalchemy.ext.asyncio import AsyncSession

_REVISIONS = text("SELECT version_num FROM alembic_version ORDER BY version_num")
_TABLE_NAMES = text(
    "SELECT table_name FROM information_schema.tables "
    "WHERE table_schema = current_schema() AND table_type = 'BASE TABLE' ORDER BY table_name"
)
_REVISION_TABLE = "alembic_version"
_DROP_SCHEMA = text("DROP SCHEMA IF EXISTS public CASCADE")
_CREATE_SCHEMA = text("CREATE SCHEMA public")


def _quoted(name: str) -> str:
    """DB에서 읽은 테이블 이름을 SQL에 넣을 수 있게 따옴표로 쌉니다."""
    escaped = name.replace('"', '""')
    return f'"{escaped}"'


class SchemaRepository:
    """DB의 틀에 관한 읽기."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def revisions(self) -> list[str]:
        """
        지금 적용된 변경 이력의 끝들을 읽습니다.

        @returns: 묶음마다 하나씩인 이력 번호. 이력을 적용한 적이 없으면 빈 목록
        """
        try:
            # 이력 표가 없을 때의 오류가 바깥 트랜잭션을 깨지 않게 안쪽에서 받습니다.
            async with self._session.begin_nested():
                rows = (await self._session.execute(_REVISIONS)).scalars().all()
        except ProgrammingError:
            return []
        return [str(row) for row in rows]

    async def tables_with_rows(self) -> list[str]:
        """
        줄이 하나라도 든 테이블의 이름을 내줍니다. 변경 이력 표는 세지 않습니다.

        @returns: 이름의 순서로 놓은 테이블 이름. 비어 있으면 자료가 없는 DB입니다.
        """
        names = (await self._session.execute(_TABLE_NAMES)).scalars().all()
        filled: list[str] = []
        for name in names:
            if name == _REVISION_TABLE:
                continue
            # 이름은 DB의 목록에서 읽은 값이고, 따옴표로 싸서 넣습니다.
            statement = text(f"SELECT EXISTS (SELECT 1 FROM {_quoted(name)})")  # noqa: S608
            if (await self._session.execute(statement)).scalar_one():
                filled.append(str(name))
        return filled

    async def reset(self) -> None:
        """
        DB의 테이블을 모두 지우고 빈 틀로 되돌립니다. 백업을 되살리기 직전에만 씁니다.
        """
        await self._session.execute(_DROP_SCHEMA)
        await self._session.execute(_CREATE_SCHEMA)
