"""
@file eval_run_repository.py
@description DB(CMN-DB-15) — 모델 평가 결과의 저장소. eval_runs에 닿는 코드는 여기에만 둡니다(TR-04).
@module shared.db.repositories.eval_run_repository

백엔드는 평가를 등록하고 결과를 읽어 교체를 판정하며, 작업 실행기는 다 돌린 평가의 점수를 적습니다.
"""

import uuid
from collections.abc import Sequence
from datetime import datetime
from typing import Any

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from shared.db.tables.models import EvalRunRow
from shared.domain.evals import EvalRunStatus


class EvalRunRepository:
    """모델 평가 결과의 읽기와 쓰기."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def create(self, model_id: uuid.UUID, *, dataset_version: str | None) -> EvalRunRow:
        """
        돌리는 중인 평가 하나를 등록합니다.

        @param model_id: 평가할 모델
        @param dataset_version: 모델을 학습할 때 쓴 묶음의 버전
        @returns: 등록한 평가
        """
        row = EvalRunRow(
            model_id=model_id,
            status=EvalRunStatus.RUNNING.value,
            dataset_version=dataset_version,
            sets=[],
        )
        self._session.add(row)
        await self._session.flush()
        await self._session.refresh(row)
        return row

    async def get(self, eval_run_id: uuid.UUID) -> EvalRunRow | None:
        """평가 하나를 읽습니다."""
        return await self._session.get(EvalRunRow, eval_run_id)

    async def set_job(self, eval_run_id: uuid.UUID, job_id: uuid.UUID) -> None:
        """평가를 돌리는 작업의 번호를 적습니다."""
        await self._session.execute(
            update(EvalRunRow).where(EvalRunRow.id == eval_run_id).values(job_id=job_id)
        )

    async def has_running(self, model_id: uuid.UUID) -> bool:
        """이 모델에 돌리는 중인 평가가 있는지 봅니다."""
        statement = (
            select(func.count())
            .select_from(EvalRunRow)
            .where(
                EvalRunRow.model_id == model_id,
                EvalRunRow.status == EvalRunStatus.RUNNING.value,
            )
        )
        count: int = (await self._session.execute(statement)).scalar_one()
        return count > 0

    async def latest_for_models(
        self, model_ids: Sequence[uuid.UUID], *, status: EvalRunStatus | None = None
    ) -> dict[uuid.UUID, EvalRunRow]:
        """
        모델마다 가장 나중의 평가를 읽습니다.

        @param model_ids: 모델의 번호들
        @param status: 이 상태의 평가만 볼 때 적습니다.
        @returns: 모델 번호와 가장 나중의 평가. 평가가 없는 모델은 들어 있지 않습니다.
        """
        if not model_ids:
            return {}
        statement = (
            select(EvalRunRow)
            .where(EvalRunRow.model_id.in_(model_ids))
            .order_by(EvalRunRow.created_at.desc(), EvalRunRow.id)
        )
        if status is not None:
            statement = statement.where(EvalRunRow.status == status.value)
        rows = (await self._session.execute(statement)).scalars().all()

        # 최신순으로 읽었으므로 모델마다 처음 나온 줄이 가장 나중의 평가입니다.
        latest: dict[uuid.UUID, EvalRunRow] = {}
        for row in rows:
            latest.setdefault(row.model_id, row)
        return latest

    async def mark_done(
        self,
        eval_run_id: uuid.UUID,
        *,
        profile_id: str,
        spec_label: str,
        sets: Sequence[dict[str, Any]],
        total: int,
        passed: int,
        finished_at: datetime,
    ) -> None:
        """
        끝까지 돌린 평가의 점수를 적습니다.

        @param sets: 세트별 결과
        @param total: 전체 항목 수
        @param passed: 통과한 항목 수
        """
        await self._session.execute(
            update(EvalRunRow)
            .where(EvalRunRow.id == eval_run_id)
            .values(
                status=EvalRunStatus.DONE.value,
                profile_id=profile_id,
                spec_label=spec_label,
                sets=list(sets),
                total=total,
                passed=passed,
                error_code=None,
                finished_at=finished_at,
            )
        )

    async def mark_failed(
        self, eval_run_id: uuid.UUID, error_code: str, *, finished_at: datetime
    ) -> bool:
        """
        평가를 실패로 적습니다. 이미 끝까지 돌린 평가는 건드리지 않습니다.

        @returns: 실패로 바꿨으면 True
        """
        result = await self._session.execute(
            update(EvalRunRow)
            .where(EvalRunRow.id == eval_run_id, EvalRunRow.status != EvalRunStatus.DONE.value)
            .values(
                status=EvalRunStatus.FAILED.value, error_code=error_code, finished_at=finished_at
            )
            .returning(EvalRunRow.id)
        )
        return result.first() is not None
