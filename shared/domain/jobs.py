"""
@file jobs.py
@description 공용 낱말(CMN) — 작업 큐의 상태와 작업 종류의 이름입니다.
@module shared.domain.jobs
"""

from enum import StrEnum


class JobStatus(StrEnum):
    """작업의 상태."""

    QUEUED = "queued"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    CANCELLED = "cancelled"


FINISHED_JOB_STATUSES: frozenset[JobStatus] = frozenset(
    {JobStatus.SUCCEEDED, JobStatus.FAILED, JobStatus.CANCELLED}
)


class JobKind(StrEnum):
    """작업의 종류. 작업 실행기의 처리기 등록부와 짝을 맞춥니다."""

    MODEL_IMPORT = "model_import"  # 모델 가져오기(EX-04)


class JobEventKind(StrEnum):
    """작업 진행 기록의 종류."""

    STEP = "step"
    LOG = "log"
    FINISHED = "finished"
