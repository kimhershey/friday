"""
@file memory_repository.py
@description repository 계층(SVC-MEM-03) — 장기 기억(memories)의 읽기와 쓰기입니다.
@module backend.app.repositories.memory_repository

중복 제거와 신뢰 구분의 규칙은 OpenJarvis의 기억 저장소(memory/store.py, Apache-2.0)를 따릅니다.
최대 건수를 넘으면 자동으로 뽑은 기억부터 버리고, 사용자가 직접 넣거나 확인한 기억은 마지막에 버립니다.
"""

import uuid
from collections.abc import Sequence

from sqlalchemy import case, delete, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from shared.db.tables.conversations import MemoryRow
from shared.domain.memories import RECALLABLE_TRUSTS, MemorySource, MemoryTrust

_RECALLABLE_VALUES = tuple(trust.value for trust in RECALLABLE_TRUSTS)


class DuplicateMemoryError(Exception):
    """같은 글의 기억이 이미 있을 때의 오류."""


def _escape_like(text: str) -> str:
    """찾는 글의 특수 문자가 글자 그대로 찾아지게 합니다."""
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


class MemoryRepository:
    """장기 기억의 읽기와 쓰기."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get(self, memory_id: uuid.UUID) -> MemoryRow | None:
        """기억 한 건을 읽습니다."""
        return await self._session.get(MemoryRow, memory_id)

    async def find_by_text(self, text: str) -> MemoryRow | None:
        """같은 글(대소문자 무시)의 기억을 찾습니다."""
        statement = select(MemoryRow).where(func.lower(MemoryRow.text) == text.lower())
        return (await self._session.execute(statement)).scalar_one_or_none()

    async def list_rows(
        self,
        *,
        trusts: Sequence[MemoryTrust] | None = None,
        query: str | None = None,
        limit: int | None = None,
    ) -> Sequence[MemoryRow]:
        """
        기억을 새로 넣은 것부터 내줍니다.

        @param trusts: 이 신뢰 구분만. None이면 전부
        @param query: 글에 이 말이 들어 있는 것만
        @param limit: 최대 건수
        """
        statement = select(MemoryRow).order_by(MemoryRow.created_at.desc(), MemoryRow.id)
        if trusts is not None:
            statement = statement.where(MemoryRow.trust.in_([trust.value for trust in trusts]))
        if query:
            statement = statement.where(
                MemoryRow.text.ilike(f"%{_escape_like(query)}%", escape="\\")
            )
        if limit is not None:
            statement = statement.limit(limit)
        return (await self._session.execute(statement)).scalars().all()

    async def list_recallable_texts(self, *, limit: int) -> list[str]:
        """대답에 써도 되는 기억의 글을 새로 넣은 것부터 내줍니다."""
        statement = (
            select(MemoryRow.text)
            .where(MemoryRow.trust.in_(_RECALLABLE_VALUES))
            .order_by(MemoryRow.created_at.desc(), MemoryRow.id)
            .limit(limit)
        )
        return list((await self._session.execute(statement)).scalars().all())

    async def count_by_trust(self) -> dict[MemoryTrust, int]:
        """신뢰 구분별 건수를 셉니다."""
        statement = select(MemoryRow.trust, func.count()).group_by(MemoryRow.trust)
        counts = dict.fromkeys(MemoryTrust, 0)
        for trust, count in (await self._session.execute(statement)).all():
            counts[MemoryTrust(trust)] = count
        return counts

    async def add(
        self,
        text: str,
        *,
        source: MemorySource,
        trust: MemoryTrust,
        origin: str | None = None,
        conversation_id: uuid.UUID | None = None,
    ) -> MemoryRow | None:
        """
        기억을 넣습니다. 같은 글이 이미 있으면 넣지 않습니다.

        같은 글이 있는데 새로 온 쪽이 신뢰 안 함이면, 있던 기억도 신뢰 안 함으로 내립니다.
        반대로 올리는 일은 자동으로 하지 않습니다(사용자가 확인해야 올라갑니다).

        @returns 넣은 기억. 같은 글이 있어 넣지 않았으면 None
        """
        duplicate = await self.find_by_text(text)
        if duplicate is not None:
            is_demotion = trust is MemoryTrust.UNTRUSTED and duplicate.trust in _RECALLABLE_VALUES
            if is_demotion and duplicate.source != MemorySource.USER.value:
                duplicate.trust = MemoryTrust.UNTRUSTED.value
                await self._session.flush()
            return None

        row = MemoryRow(
            text=text,
            source=source.value,
            trust=trust.value,
            origin=origin,
            conversation_id=conversation_id,
        )
        # 다른 대화가 같은 글을 동시에 넣으면 여기서 겹칩니다. 그 한 건만 물리고 넘어갑니다.
        try:
            async with self._session.begin_nested():
                self._session.add(row)
                await self._session.flush()
        except IntegrityError:
            return None
        await self._session.refresh(row)
        return row

    async def update(
        self, memory_id: uuid.UUID, *, text: str | None = None, trust: MemoryTrust | None = None
    ) -> MemoryRow | None:
        """
        기억의 글이나 신뢰 구분을 바꿉니다.

        @returns 바꾼 기억. 없는 기억이면 None
        @raises DuplicateMemoryError 바꾼 글과 같은 기억이 이미 있을 때
        """
        row = await self.get(memory_id)
        if row is None:
            return None
        if text is not None and text != row.text:
            duplicate = await self.find_by_text(text)
            if duplicate is not None and duplicate.id != memory_id:
                raise DuplicateMemoryError(text)
            row.text = text
        if trust is not None:
            row.trust = trust.value
        await self._session.flush()
        await self._session.refresh(row)
        return row

    async def delete(self, memory_id: uuid.UUID) -> bool:
        """기억 한 건을 지웁니다. 지웠으면 True"""
        statement = delete(MemoryRow).where(MemoryRow.id == memory_id).returning(MemoryRow.id)
        return (await self._session.execute(statement)).scalar_one_or_none() is not None

    async def count(self) -> int:
        """저장된 기억의 전체 건수를 셉니다."""
        statement = select(func.count()).select_from(MemoryRow)
        return (await self._session.execute(statement)).scalar_one()

    async def evict_over_limit(self, *, max_count: int) -> int:
        """
        건수가 한도를 넘으면 넘는 만큼 버립니다.

        자동으로 뽑은 기억과 확인을 기다리는 기억을 오래된 것부터 버리고,
        사용자가 직접 넣거나 확인한 기억은 그것만으로 한도를 넘을 때에만 오래된 것부터 버립니다.

        @param max_count: 남길 최대 건수
        @returns 버린 건수
        """
        excess = await self.count() - max_count
        if excess <= 0:
            return 0

        # 사용자가 믿기로 한 기억은 뒤에 세워, 다른 기억을 다 버린 뒤에야 차례가 옵니다.
        kept_longer = case((MemoryRow.trust == MemoryTrust.TRUSTED.value, 1), else_=0)
        victims = (
            select(MemoryRow.id)
            .order_by(kept_longer, MemoryRow.created_at, MemoryRow.id)
            .limit(excess)
        )
        statement = delete(MemoryRow).where(MemoryRow.id.in_(victims)).returning(MemoryRow.id)
        return len((await self._session.execute(statement)).scalars().all())
