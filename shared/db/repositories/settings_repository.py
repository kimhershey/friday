"""
@file settings_repository.py
@description DB(CMN-DB-09) — 설정 저장소. settings 테이블에 닿는 코드는 여기에만 둡니다.
@module shared.db.repositories.settings_repository
"""

from typing import Any

from sqlalchemy import delete, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from shared.db.tables.settings import SettingRow


class SettingsRepository:
    """settings 테이블의 읽기와 쓰기."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get(self, key: str) -> Any | None:
        """
        설정 값 하나를 읽습니다.

        @param key: 설정 키
        @returns: 저장된 값. 없으면 None
        """
        result = await self._session.execute(select(SettingRow.value).where(SettingRow.key == key))
        return result.scalar_one_or_none()

    async def get_by_prefix(self, prefix: str) -> dict[str, Any]:
        """
        같은 머리말로 시작하는 설정을 모두 읽습니다.

        @param prefix: 키의 머리말(예: "ui.")
        @returns: 키와 값의 사전
        """
        statement = (
            select(SettingRow.key, SettingRow.value)
            .where(SettingRow.key.startswith(prefix, autoescape=True))
            .order_by(SettingRow.key)
        )
        result = await self._session.execute(statement)
        return {row.key: row.value for row in result}

    async def set(self, key: str, value: Any) -> None:
        """
        설정 값을 저장합니다. 이미 있으면 덮어씁니다.

        @param key: 설정 키
        @param value: JSON으로 담을 수 있는 값
        """
        statement = insert(SettingRow).values(key=key, value=value)
        statement = statement.on_conflict_do_update(
            index_elements=[SettingRow.key],
            set_={"value": statement.excluded.value, "updated_at": func.now()},
        )
        await self._session.execute(statement)

    async def delete(self, key: str) -> bool:
        """
        설정 값을 지웁니다.

        @param key: 설정 키
        @returns: 지운 것이 있으면 True
        """
        result = await self._session.execute(
            delete(SettingRow).where(SettingRow.key == key).returning(SettingRow.key)
        )
        return result.scalar_one_or_none() is not None
