"""
@file procedure_service.py
@description service 계층(SVC-BLT) — 자주 쓰는 여러 단계 작업을 이름을 붙여 저장하고, 이름으로 다시 꺼냅니다(AG-07).
@module backend.app.services.procedure_service

절차는 사람의 말로 적은 단계의 목록입니다. 이 서비스는 저장하고 꺼내기만 하고, 단계를 실제로 수행하는 것은
꺼낸 단계를 읽은 대화 모델입니다. 그래서 단계마다 평소와 같은 도구, 등급, 승인을 거칩니다.
저장된 이름은 모델에 알려 주는 도구 설명에 실리므로, 바뀔 때마다 기억해 둔 이름 목록을 새로 읽습니다.
"""

import logging
import uuid
from collections.abc import Callable, Sequence
from datetime import UTC, datetime

from fastapi import status
from sqlalchemy.exc import SQLAlchemyError

from backend.app.core.errors import ApiError
from backend.app.repositories.procedure_repository import ProcedureRepository
from backend.app.schemas.procedures import ProcedureList, ProcedureView
from shared.db.engine import SessionFactory, session_scope
from shared.db.tables.jobs import ProcedureRow
from shared.domain.procedures import (
    MAX_PROCEDURE_NAME_CHARACTERS,
    MAX_PROCEDURE_STEP_CHARACTERS,
    MAX_PROCEDURE_STEPS,
    MAX_PROCEDURES,
    clean_procedure_name,
    clean_procedure_steps,
    match_procedure_names,
    procedure_key,
)

logger = logging.getLogger(__name__)

CODE_NOT_FOUND = "procedure_not_found"
CODE_AMBIGUOUS = "procedure_ambiguous"
CODE_DUPLICATE = "procedure_duplicate"
CODE_LIMIT = "procedure_limit"
CODE_INVALID = "procedure_invalid"

_NAME_SEPARATOR = ", "
_NOT_FOUND = "그런 이름의 저장된 절차가 없습니다"
_AMBIGUOUS = "이름이 비슷한 절차가 여럿입니다: {names}"
_DUPLICATE = "같은 이름의 절차가 이미 있습니다: {name}"
_LIMIT = "절차는 {limit}개까지 저장할 수 있습니다"
_NO_NAME = "절차의 이름이 비어 있습니다"
_LONG_NAME = "절차의 이름은 {limit}자까지 적을 수 있습니다"
_NO_STEPS = "절차에는 단계가 하나 이상 있어야 합니다"
_MANY_STEPS = "절차의 단계는 {limit}개까지 적을 수 있습니다"
_LONG_STEP = "{order}번째 단계가 너무 깁니다({limit}자까지)"


def _utc_now() -> datetime:
    return datetime.now(UTC)


def _view(row: ProcedureRow) -> ProcedureView:
    """테이블의 줄을 화면용으로 바꿉니다."""
    return ProcedureView(
        id=row.id,
        name=row.name,
        steps=list(row.steps),
        run_count=row.run_count,
        last_run_at=row.last_run_at,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


def _invalid(detail: str) -> ApiError:
    return ApiError(status.HTTP_422_UNPROCESSABLE_CONTENT, CODE_INVALID, detail)


def _not_found() -> ApiError:
    return ApiError(status.HTTP_404_NOT_FOUND, CODE_NOT_FOUND, _NOT_FOUND)


class ProcedureService:
    """저장한 절차의 서비스."""

    def __init__(
        self,
        *,
        session_factory: SessionFactory,
        max_count: int = MAX_PROCEDURES,
        clock: Callable[[], datetime] = _utc_now,
    ) -> None:
        """
        @param session_factory: DB 세션을 만드는 공장
        @param max_count: 저장해 둘 수 있는 절차의 수
        @param clock: 지금 시각(UTC)을 내주는 시계
        """
        self._session_factory = session_factory
        self._max_count = max_count
        self._clock = clock
        self._names: tuple[str, ...] = ()

    # ── 이름 목록 ─────────────────────────────────────────────

    @property
    def names(self) -> tuple[str, ...]:
        """기억해 둔 절차의 이름(이름의 차례로). 모델에 알려 주는 도구 설명에 씁니다."""
        return self._names

    async def load(self) -> bool:
        """
        저장된 절차의 이름을 읽어 기억해 둡니다. 백엔드가 뜰 때 한 번 부릅니다.

        DB에 닿지 못해도 백엔드는 뜹니다. 그때는 다음에 절차를 읽거나 바꿀 때 이름을 기억합니다.

        @returns: 읽었으면 True
        """
        try:
            async with session_scope(self._session_factory) as session:
                rows = await ProcedureRepository(session).list_rows()
        except (SQLAlchemyError, OSError):
            logger.warning("저장한 절차: 이름을 읽지 못했습니다. 다음에 읽을 때 다시 기억합니다")
            return False
        self._remember(rows)
        return True

    def _remember(self, rows: Sequence[ProcedureRow]) -> None:
        self._names = tuple(row.name for row in rows)

    # ── 읽기 ──────────────────────────────────────────────────

    async def list_procedures(self) -> ProcedureList:
        """저장한 절차를 이름의 차례로 내줍니다."""
        async with session_scope(self._session_factory) as session:
            rows = await ProcedureRepository(session).list_rows()
            self._remember(rows)
            return ProcedureList(items=[_view(row) for row in rows], limit=self._max_count)

    async def _find_row(self, repository: ProcedureRepository, spoken: str) -> ProcedureRow:
        """
        사용자가 부른 말에 맞는 절차를 찾습니다.

        @raises ApiError: 맞는 절차가 없거나(404), 하나로 좁혀지지 않을 때(409)
        """
        rows = await repository.list_rows()
        by_name = {row.name: row for row in rows}
        matches = match_procedure_names(list(by_name), spoken)
        if not matches:
            raise _not_found()
        if len(matches) > 1:
            detail = _AMBIGUOUS.format(names=_NAME_SEPARATOR.join(matches))
            raise ApiError(status.HTTP_409_CONFLICT, CODE_AMBIGUOUS, detail)
        return by_name[matches[0]]

    async def find(self, spoken: str) -> ProcedureView:
        """
        사용자가 부른 말에 맞는 절차를 내줍니다. 실행했다고 적지는 않습니다.

        @param spoken: 절차의 이름이나 그 이름이 든 말
        @raises ApiError: 맞는 절차가 없거나 하나로 좁혀지지 않을 때
        """
        async with session_scope(self._session_factory) as session:
            return _view(await self._find_row(ProcedureRepository(session), spoken))

    # ── 쓰기 ──────────────────────────────────────────────────

    def _check(self, name: str, steps: Sequence[str]) -> tuple[str, list[str]]:
        """
        이름과 단계를 다듬고 한도를 확인합니다.

        @returns: 다듬은 이름과 단계
        @raises ApiError: 비었거나 한도를 넘을 때(422)
        """
        clean_name = clean_procedure_name(name)
        if not clean_name:
            raise _invalid(_NO_NAME)
        if len(clean_name) > MAX_PROCEDURE_NAME_CHARACTERS:
            raise _invalid(_LONG_NAME.format(limit=MAX_PROCEDURE_NAME_CHARACTERS))
        clean_steps = clean_procedure_steps(steps)
        if not clean_steps:
            raise _invalid(_NO_STEPS)
        if len(clean_steps) > MAX_PROCEDURE_STEPS:
            raise _invalid(_MANY_STEPS.format(limit=MAX_PROCEDURE_STEPS))
        for order, step in enumerate(clean_steps, start=1):
            if len(step) > MAX_PROCEDURE_STEP_CHARACTERS:
                detail = _LONG_STEP.format(order=order, limit=MAX_PROCEDURE_STEP_CHARACTERS)
                raise _invalid(detail)
        return clean_name, clean_steps

    async def save(
        self, name: str, steps: Sequence[str], *, replace: bool = False
    ) -> ProcedureView:
        """
        절차를 저장합니다.

        @param name: 절차의 이름
        @param steps: 사람의 말로 적은 단계(차례대로)
        @param replace: 같은 이름의 절차가 있으면 단계를 새것으로 바꿀지
        @raises ApiError: 이름이나 단계가 한도를 벗어날 때(422), 같은 이름이 있는데 바꾸라고 하지 않았을 때(409),
            저장할 수 있는 수를 넘을 때(409)
        """
        clean_name, clean_steps = self._check(name, steps)
        async with session_scope(self._session_factory) as session:
            repository = ProcedureRepository(session)
            key = procedure_key(clean_name)
            existing = await repository.find_by_key(key)

            # 1) 같은 이름이 있으면 바꾸라고 했을 때만 단계를 바꿉니다.
            if existing is not None:
                if not replace:
                    detail = _DUPLICATE.format(name=existing.name)
                    raise ApiError(status.HTTP_409_CONFLICT, CODE_DUPLICATE, detail)
                row = await repository.replace_steps(existing, name=clean_name, steps=clean_steps)
            # 2) 없으면 한도 안에서 새로 넣습니다.
            else:
                if await repository.count() >= self._max_count:
                    detail = _LIMIT.format(limit=self._max_count)
                    raise ApiError(status.HTTP_409_CONFLICT, CODE_LIMIT, detail)
                row = await repository.add(name=clean_name, name_key=key, steps=clean_steps)
            view = _view(row)
            self._remember(await repository.list_rows())
        return view

    async def start_run(self, spoken: str) -> ProcedureView:
        """
        실행할 절차를 꺼내고, 실행했다고 적습니다. 단계의 수행은 꺼낸 쪽(대화 모델)이 합니다.

        @param spoken: 절차의 이름이나 그 이름이 든 말
        @raises ApiError: 맞는 절차가 없거나 하나로 좁혀지지 않을 때
        """
        async with session_scope(self._session_factory) as session:
            repository = ProcedureRepository(session)
            row = await self._find_row(repository, spoken)
            await repository.mark_run(row, now=self._clock())
            await session.refresh(row)
            return _view(row)

    async def delete(self, procedure_id: uuid.UUID) -> None:
        """
        절차를 번호로 지웁니다.

        @raises ApiError: 없는 절차일 때(404)
        """
        async with session_scope(self._session_factory) as session:
            repository = ProcedureRepository(session)
            row = await repository.get(procedure_id)
            if row is None:
                raise _not_found()
            await repository.delete(row)
            self._remember(await repository.list_rows())

    async def delete_by_name(self, spoken: str) -> ProcedureView:
        """
        사용자가 부른 말에 맞는 절차를 지웁니다.

        @returns: 지운 절차
        @raises ApiError: 맞는 절차가 없거나 하나로 좁혀지지 않을 때
        """
        async with session_scope(self._session_factory) as session:
            repository = ProcedureRepository(session)
            row = await self._find_row(repository, spoken)
            view = _view(row)
            await repository.delete(row)
            self._remember(await repository.list_rows())
        return view
