"""
@file ports.py
@description 작업 큐(SCH-QUEUE-01) — 작업 처리기가 따르는 약속과, 처리기가 받는 작업의 손잡이입니다.
@module scheduler.jobs.ports

새 종류의 긴 작업은 처리기 하나를 만들어 등록부에 더하면 됩니다(PRE-05). 실행기는 종류를 모릅니다.
"""

import asyncio
import uuid
from collections.abc import Mapping
from typing import Any, Protocol

from shared.db.engine import SessionFactory, session_scope
from shared.db.repositories.jobs_repository import JobsRepository
from shared.domain.jobs import JobEventKind, JobKind, JobStatus


class JobError(Exception):
    """
    처리기가 작업을 실패로 끝낼 때 올리는 오류.

    @param code: 화면이 문구를 고를 때 쓰는 오류 부호
    @param detail: 개발자용 설명. 비밀 값은 넣지 않습니다.
    """

    def __init__(self, code: str, detail: str) -> None:
        super().__init__(detail)
        self.code = code
        self.detail = detail


class JobCancelledError(Exception):
    """취소 요청을 보고 처리기가 멈출 때 올리는 오류."""


class JobContext:
    """
    처리기가 받는 작업 하나의 손잡이. 단계와 진행을 적고 취소 요청을 확인합니다.

    @param session_factory: DB 세션을 만드는 공장
    @param job_id: 작업 번호
    @param kind: 작업의 종류
    @param payload: 백엔드가 넘긴 값
    @param attempt: 몇 번째로 집어 간 것인지(1부터)
    """

    def __init__(
        self,
        *,
        session_factory: SessionFactory,
        job_id: uuid.UUID,
        kind: str,
        payload: Mapping[str, Any],
        attempt: int,
    ) -> None:
        self._session_factory = session_factory
        self.job_id = job_id
        self.kind = kind
        self.payload = payload
        self.attempt = attempt
        self._cancel_requested = asyncio.Event()

    @property
    def is_cancel_requested(self) -> bool:
        """취소 요청이 들어와 있는지."""
        return self._cancel_requested.is_set()

    def mark_cancel_requested(self) -> None:
        """실행기가 취소 요청을 읽었을 때 부릅니다."""
        self._cancel_requested.set()

    def raise_if_cancelled(self) -> None:
        """
        취소 요청이 들어와 있으면 멈춥니다. 처리기는 단계 사이와 긴 반복 안에서 부릅니다.

        @raises JobCancelledError 취소 요청이 들어와 있을 때
        """
        if self._cancel_requested.is_set():
            raise JobCancelledError

    async def enter_step(self, step: str, *, progress: float | None = None) -> None:
        """
        새 단계에 들어섰음을 적습니다. 들어서기 전에 취소 요청을 확인합니다.

        @param step: 단계 이름
        @param progress: 전체 진행 정도(0~1)
        @raises JobCancelledError 취소 요청이 들어와 있을 때
        """
        self.raise_if_cancelled()
        async with session_scope(self._session_factory) as session:
            await JobsRepository(session).set_step(self.job_id, step, progress=progress)

    async def report_progress(self, progress: float) -> None:
        """
        진행 정도를 적고 취소 요청을 읽습니다.

        @param progress: 전체 진행 정도(0~1)
        @raises JobCancelledError 취소 요청이 들어와 있을 때
        """
        async with session_scope(self._session_factory) as session:
            cancel_requested = await JobsRepository(session).heartbeat(
                self.job_id, progress=progress
            )
        if cancel_requested:
            self.mark_cancel_requested()
        self.raise_if_cancelled()

    async def log(self, message: str, data: dict[str, Any] | None = None) -> None:
        """
        진행 기록 한 줄을 남깁니다.

        @param message: 사람이 읽는 글. 비밀 값은 넣지 않습니다.
        @param data: 함께 남길 값
        """
        async with session_scope(self._session_factory) as session:
            await JobsRepository(session).add_event(self.job_id, JobEventKind.LOG, message, data)


class JobHandler(Protocol):
    """작업 종류 하나를 처리하는 약속."""

    @property
    def kind(self) -> JobKind:
        """이 처리기가 맡는 작업의 종류."""
        ...

    async def run(self, job: JobContext) -> dict[str, Any] | None:
        """
        작업을 처리합니다.

        @param job: 작업의 손잡이
        @returns 작업에 남길 결과
        @raises JobError 실패로 끝낼 때
        @raises JobCancelledError 취소 요청을 보고 멈출 때
        """
        ...

    async def on_unfinished(
        self, job: JobContext, status: JobStatus, error_code: str | None
    ) -> None:
        """
        작업이 성공하지 못하고 끝났을 때(실패, 취소) 뒷정리를 합니다.

        @param job: 작업의 손잡이
        @param status: 끝난 상태
        @param error_code: 실패한 이유의 부호
        """
        ...
