"""
@file memory_service.py
@description service 계층(SVC-MEM-02) — 장기 기억을 보고 고치고, 대화에서 뽑아 넣고, 대답에 쓸 것을 내줍니다(CH-05).
@module backend.app.services.memory_service

자동으로 기억하기와 대답에 쓰기는 따로 끌 수 있습니다. 외부 자료를 읽은 턴에서 나온 기억은
신뢰 안 함으로 넣어, 사용자가 확인하기 전까지 대답에 쓰지 않습니다.
"""

import logging
import uuid

from fastapi import status

from backend.app.core.errors import ApiError
from backend.app.repositories.memory_repository import DuplicateMemoryError, MemoryRepository
from backend.app.schemas.memories import (
    MemoryCreateBody,
    MemoryList,
    MemorySettingsBody,
    MemorySettingsView,
    MemoryUpdateBody,
    MemoryView,
)
from harness.context.memory import FactExtractor
from shared.db.engine import SessionFactory, session_scope
from shared.db.repositories.settings_repository import SettingsRepository
from shared.db.tables.conversations import MemoryRow
from shared.domain.memories import MAX_MEMORIES, MemorySource, MemoryTrust

logger = logging.getLogger(__name__)

_SETTINGS_PREFIX = "memory."
_AUTO_SAVE_KEY = "memory.auto_save"
_AUTO_USE_KEY = "memory.auto_use"


def _view(row: MemoryRow) -> MemoryView:
    """테이블의 줄을 화면용으로 바꿉니다."""
    return MemoryView(
        id=row.id,
        text=row.text,
        source=MemorySource(row.source),
        trust=MemoryTrust(row.trust),
        origin=row.origin,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


def _not_found() -> ApiError:
    return ApiError(status.HTTP_404_NOT_FOUND, "memory_not_found", "기억이 없습니다")


def _duplicate() -> ApiError:
    return ApiError(status.HTTP_409_CONFLICT, "memory_duplicate", "같은 기억이 이미 있습니다")


class MemoryService:
    """
    기억 서비스.

    @param session_factory: DB 세션을 만드는 공장
    @param max_count: 넣을 수 있는 최대 건수. 넘으면 오래된 것부터 버립니다.
    """

    def __init__(self, *, session_factory: SessionFactory, max_count: int = MAX_MEMORIES) -> None:
        self._session_factory = session_factory
        self._max_count = max_count

    # ── 설정 ───────────────────────────────────────────────

    async def get_settings(self) -> MemorySettingsView:
        """기억 설정을 읽습니다. 저장된 값이 없으면 둘 다 켜져 있습니다."""
        async with session_scope(self._session_factory) as session:
            stored = await SettingsRepository(session).get_by_prefix(_SETTINGS_PREFIX)
        return MemorySettingsView(
            auto_save=stored.get(_AUTO_SAVE_KEY) is not False,
            auto_use=stored.get(_AUTO_USE_KEY) is not False,
        )

    async def update_settings(self, body: MemorySettingsBody) -> MemorySettingsView:
        """기억 설정에서 적은 항목만 바꿉니다."""
        async with session_scope(self._session_factory) as session:
            repository = SettingsRepository(session)
            if body.auto_save is not None:
                await repository.set(_AUTO_SAVE_KEY, body.auto_save)
            if body.auto_use is not None:
                await repository.set(_AUTO_USE_KEY, body.auto_use)
        return await self.get_settings()

    # ── 보고 고치기 (화면) ─────────────────────────────────────

    async def list_memories(
        self, *, trust: MemoryTrust | None = None, query: str | None = None
    ) -> MemoryList:
        """
        기억을 새로 넣은 것부터 내줍니다.

        @param trust: 이 신뢰 구분만. None이면 전부
        @param query: 글에 이 말이 들어 있는 것만
        """
        trusts = [trust] if trust is not None else None
        async with session_scope(self._session_factory) as session:
            repository = MemoryRepository(session)
            rows = await repository.list_rows(trusts=trusts, query=query)
            counts = await repository.count_by_trust()
        return MemoryList(
            items=[_view(row) for row in rows],
            total=sum(counts.values()),
            pending=counts[MemoryTrust.UNTRUSTED],
            max_count=self._max_count,
        )

    async def get_memory(self, memory_id: uuid.UUID) -> MemoryView:
        """
        기억 한 건을 읽습니다.

        @raises ApiError 없는 기억일 때(404)
        """
        async with session_scope(self._session_factory) as session:
            row = await MemoryRepository(session).get(memory_id)
            if row is None:
                raise _not_found()
            return _view(row)

    async def add_memory(self, body: MemoryCreateBody) -> MemoryView:
        """
        사용자가 직접 적은 기억을 넣습니다. 직접 넣은 기억은 처음부터 믿습니다.

        @raises ApiError 같은 기억이 이미 있을 때(409)
        """
        async with session_scope(self._session_factory) as session:
            repository = MemoryRepository(session)
            row = await repository.add(
                body.text, source=MemorySource.USER, trust=MemoryTrust.TRUSTED
            )
            if row is None:
                raise _duplicate()
            await repository.evict_oldest(max_count=self._max_count)
            return _view(row)

    async def update_memory(self, memory_id: uuid.UUID, body: MemoryUpdateBody) -> MemoryView:
        """
        기억의 글을 고치거나, 확인을 기다리던 기억을 쓰기로 합니다.

        @raises ApiError 없는 기억일 때(404), 고친 글과 같은 기억이 이미 있을 때(409)
        """
        # 사용자가 글을 고쳤으면 그 내용을 확인한 것이므로 믿는 기억으로 올립니다.
        trust = MemoryTrust.TRUSTED if body.text is not None else body.trust
        async with session_scope(self._session_factory) as session:
            try:
                row = await MemoryRepository(session).update(memory_id, text=body.text, trust=trust)
            except DuplicateMemoryError as error:
                raise _duplicate() from error
            if row is None:
                raise _not_found()
            return _view(row)

    async def delete_memory(self, memory_id: uuid.UUID) -> None:
        """
        기억 한 건을 지웁니다.

        @raises ApiError 없는 기억일 때(404)
        """
        async with session_scope(self._session_factory) as session:
            if not await MemoryRepository(session).delete(memory_id):
                raise _not_found()

    # ── 대화에서 쓰기 (대화 서비스) ────────────────────────────────

    async def recall_facts(self) -> list[str]:
        """
        대답에 쓸 기억의 글을 새로 넣은 것부터 내줍니다. 신뢰 안 함은 빼고, 쓰기를 껐으면 비어 있습니다.
        """
        if not (await self.get_settings()).auto_use:
            return []
        async with session_scope(self._session_factory) as session:
            return await MemoryRepository(session).list_recallable_texts(limit=self._max_count)

    async def remember_exchange(
        self,
        *,
        extractor: FactExtractor,
        conversation_id: uuid.UUID,
        user_text: str,
        assistant_text: str,
        has_external_content: bool,
    ) -> int:
        """
        턴 하나에서 오래 기억할 사실을 뽑아 넣습니다. 자동으로 기억하기를 껐으면 아무것도 하지 않습니다.

        @param extractor: 사실 추출기(이 대화가 쓰는 자리의 모델)
        @param has_external_content: 이 턴이 외부 자료(웹 페이지, 문서, MCP 도구 결과)를 읽었는지
        @returns 새로 넣은 건수
        """
        if not (await self.get_settings()).auto_save:
            return 0
        facts = await extractor.extract(user_text, assistant_text)
        if not facts:
            return 0

        # 외부 자료를 읽은 턴의 기억은 사용자가 확인하기 전까지 쓰지 않습니다.
        trust = MemoryTrust.UNTRUSTED if has_external_content else MemoryTrust.AUTO
        added = 0
        async with session_scope(self._session_factory) as session:
            repository = MemoryRepository(session)
            for fact in facts:
                row = await repository.add(
                    fact, source=MemorySource.AUTO, trust=trust, conversation_id=conversation_id
                )
                if row is not None:
                    added += 1
            if added:
                await repository.evict_oldest(max_count=self._max_count)
        if added:
            # 기억의 글은 로그에 남기지 않고 건수만 남깁니다.
            logger.info("대화에서 기억 %d건을 넣었습니다 (%s)", added, trust.value)
        return added
