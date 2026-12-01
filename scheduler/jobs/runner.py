"""
@file runner.py
@description 작업 큐(SCH-QUEUE-02) — 큐에서 작업을 집어 처리기에 넘기고, 결과와 실패를 적습니다.
@module scheduler.jobs.runner

백엔드와는 작업 테이블로만 이어집니다(IF-04). 작업은 한 번에 하나씩 처리합니다. 모델의 시험 적재처럼
GPU를 통째로 쓰는 작업이 겹치지 않게 하기 위해서입니다.
"""

import asyncio
import contextlib
import logging
from collections.abc import Sequence

from scheduler.jobs.ports import JobCancelledError, JobContext, JobError, JobHandler
from shared.config.settings import JobQueueSettings
from shared.db.engine import SessionFactory, session_scope
from shared.db.repositories.jobs_repository import WORKER_LOST_ERROR_CODE, JobsRepository
from shared.db.tables.jobs import JobRow
from shared.domain.jobs import JobKind, JobStatus

logger = logging.getLogger(__name__)

_UNEXPECTED_ERROR_CODE = "job_failed"


class JobRunner:
    """
    작업 실행기.

    @param session_factory: DB 세션을 만드는 공장
    @param handlers: 작업 처리기. 종류마다 하나입니다.
    @param settings: 큐를 살피는 간격과 멈춘 작업의 기준
    """

    def __init__(
        self,
        *,
        session_factory: SessionFactory,
        handlers: Sequence[JobHandler],
        settings: JobQueueSettings,
    ) -> None:
        self._session_factory = session_factory
        self._settings = settings
        self._handlers: dict[str, JobHandler] = {}
        for handler in handlers:
            if handler.kind.value in self._handlers:
                raise ValueError(f"처리기가 두 번 등록됐습니다: {handler.kind.value}")
            self._handlers[handler.kind.value] = handler

    @property
    def kinds(self) -> list[JobKind]:
        """처리할 수 있는 작업의 종류."""
        return [handler.kind for handler in self._handlers.values()]

    async def run(self, stop_event: asyncio.Event) -> None:
        """
        멈추라는 신호가 올 때까지 큐를 살핍니다.

        @param stop_event: 켜지면 멈춥니다. 처리 중인 작업은 다음에 다시 집어 갑니다.
        """
        logger.info("작업 큐 시작: %s", ", ".join(sorted(self._handlers)) or "처리기 없음")
        while not stop_event.is_set():
            handled = await self._run_once_safely()
            if handled:
                continue
            # 할 일이 없으면 다음 살핌까지 기다리되, 멈추라는 신호에는 바로 깹니다.
            with contextlib.suppress(TimeoutError):
                async with asyncio.timeout(self._settings.poll_seconds):
                    await stop_event.wait()

    async def run_once(self) -> bool:
        """
        멈춘 작업을 되돌리고, 기다리는 작업 하나를 집어 끝까지 처리합니다.

        @returns 작업을 처리했으면 True, 기다리는 작업이 없으면 False
        """
        await self._recover_stale()

        async with session_scope(self._session_factory) as session:
            claimed = await JobsRepository(session).claim_next(self.kinds)
            if claimed is None:
                return False
            context = self._context(claimed)

        await self._process(context)
        return True

    # ── 안쪽 ─────────────────────────────────────────────

    async def _run_once_safely(self) -> bool:
        """한 번 살피되, DB가 잠깐 내려가도 실행기가 죽지 않게 합니다."""
        try:
            return await self.run_once()
        except Exception:
            logger.exception("작업 큐를 살피다 오류가 났습니다")
            return False

    def _context(self, job: JobRow) -> JobContext:
        return JobContext(
            session_factory=self._session_factory,
            job_id=job.id,
            kind=job.kind,
            payload=dict(job.payload),
            attempt=job.attempt,
        )

    async def _recover_stale(self) -> None:
        """작업자가 죽어 멈춘 작업을 되돌리고, 시도 횟수를 다 쓴 작업의 뒷정리를 맡깁니다."""
        async with session_scope(self._session_factory) as session:
            touched = await JobsRepository(session).requeue_stale(
                stale_seconds=self._settings.stale_seconds,
                max_attempts=self._settings.max_attempts,
            )
            lost = [self._context(job) for job in touched if job.status == JobStatus.FAILED.value]
            requeued = len(touched) - len(lost)

        if requeued:
            logger.warning("멈춘 작업 %d개를 다시 큐에 넣었습니다", requeued)
        for context in lost:
            logger.error("작업자가 응답하지 않아 작업을 끝냈습니다: %s", context.job_id)
            await self._notify_unfinished(context, JobStatus.FAILED, WORKER_LOST_ERROR_CODE)

    async def _process(self, context: JobContext) -> None:
        """작업 하나를 처리기에 넘기고 끝난 상태를 적습니다."""
        handler = self._handlers[context.kind]
        logger.info("작업 시작: %s (%s, %d번째)", context.job_id, context.kind, context.attempt)

        # 처리기가 도는 동안 살아 있다고 알리고 취소 요청을 읽습니다.
        heartbeat = asyncio.create_task(self._beat(context), name=f"job-heartbeat-{context.job_id}")
        status = JobStatus.SUCCEEDED
        error_code: str | None = None
        error_detail: str | None = None
        result: dict[str, object] | None = None
        try:
            result = await handler.run(context)
        except JobCancelledError:
            status = JobStatus.CANCELLED
        except JobError as error:
            status, error_code, error_detail = JobStatus.FAILED, error.code, error.detail
        except Exception as error:
            # 예외의 글에는 주소나 경로가 섞일 수 있어 종류만 남깁니다.
            logger.exception("작업 처리 중 예상하지 못한 오류: %s", context.job_id)
            status, error_code = JobStatus.FAILED, _UNEXPECTED_ERROR_CODE
            error_detail = error.__class__.__name__
        finally:
            heartbeat.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await heartbeat

        async with session_scope(self._session_factory) as session:
            await JobsRepository(session).finish(
                context.job_id,
                status,
                result=result,
                error_code=error_code,
                error_detail=error_detail,
            )
        logger.info("작업 끝: %s (%s)", context.job_id, error_code or status.value)

        if status is not JobStatus.SUCCEEDED:
            await self._notify_unfinished(context, status, error_code)

    async def _notify_unfinished(
        self, context: JobContext, status: JobStatus, error_code: str | None
    ) -> None:
        """성공하지 못한 작업의 뒷정리를 처리기에 맡깁니다. 뒷정리의 실패는 기록만 합니다."""
        handler = self._handlers.get(context.kind)
        if handler is None:
            return
        try:
            await handler.on_unfinished(context, status, error_code)
        except Exception:
            logger.exception("작업의 뒷정리에 실패했습니다: %s", context.job_id)

    async def _beat(self, context: JobContext) -> None:
        """정해진 간격으로 살아 있다고 알리고, 취소 요청이 오면 처리기에 전합니다."""
        while True:
            await asyncio.sleep(self._settings.heartbeat_seconds)
            try:
                async with session_scope(self._session_factory) as session:
                    cancel_requested = await JobsRepository(session).heartbeat(context.job_id)
            except Exception:
                logger.warning("작업이 살아 있다는 알림을 적지 못했습니다: %s", context.job_id)
                continue
            if cancel_requested:
                context.mark_cancel_requested()
