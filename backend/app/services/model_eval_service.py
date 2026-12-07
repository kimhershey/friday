"""
@file model_eval_service.py
@description service 계층(SVC-MODEL-05) — 학습 결과물의 평가 요청, 교체 판정, 교체, 되돌리기입니다(TR-04, NF-17).
@module backend.app.services.model_eval_service

평가는 모델을 GPU에 올려 세트를 모두 돌리는 긴 일이라 여기서 하지 않고 작업(Job)으로 등록합니다(규칙 4).
지금 대화에 쓰는 모델(일반 모드의 chat_main 자리)의 점수와 견줘, 전체 점수가 2%p 이상 오르고 어느 세트도
1%p 넘게 내리지 않을 때만 교체를 제안합니다. 교체해도 이전 모델은 지우지 않고, 한 번에 되돌릴 수 있습니다.
"""

import uuid
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime

from fastapi import status
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.core.errors import ApiError
from backend.app.schemas.model_evals import (
    EvalBoardView,
    EvalCriteriaView,
    EvalModelView,
    EvalRunView,
    EvalSetView,
    ReplaceVerdictView,
    RollbackView,
    SetChangeView,
)
from backend.app.services.slot_service import SlotService
from eval.cases import list_eval_set_ids, load_eval_set
from shared.db.engine import SessionFactory, session_scope
from shared.db.repositories.eval_run_repository import EvalRunRepository
from shared.db.repositories.jobs_repository import JobsRepository
from shared.db.repositories.models_repository import ModelsRepository, can_serve_chat
from shared.db.tables.jobs import JobRow
from shared.db.tables.models import EvalRunRow, ModelRow
from shared.domain.evals import (
    EVAL_RUN_ID_PAYLOAD_KEY,
    EVAL_SLOT,
    MIN_TOKENS_PER_SECOND,
    REPLACE_MAX_SET_DROP,
    REPLACE_MIN_GAIN,
    EvalRunStatus,
    ModelEvalStep,
    ReplaceVerdict,
    SetScore,
    judge_replacement,
    overall_score,
    parse_set_scores,
)
from shared.domain.jobs import FINISHED_JOB_STATUSES, JobKind, JobStatus
from shared.domain.models import ModelKind, ModelStatus, OriginKind
from shared.domain.operating_mode import OperatingMode

_CANCELLED_CODE = "eval_cancelled"
_STEPS = {step.value: step for step in ModelEvalStep}
_TOKENS_PER_SECOND_KEY = "tokens_per_second"
_CRITERIA = EvalCriteriaView(
    min_gain=REPLACE_MIN_GAIN,
    max_set_drop=REPLACE_MAX_SET_DROP,
    min_tokens_per_second=MIN_TOKENS_PER_SECOND,
)


@dataclass(frozen=True)
class _Snapshot:
    """
    한 번 읽은 평가의 형편.

    @param baseline: 지금 대화에 쓰는 모델
    @param candidates: 밖에서 학습해 가져온 모델들
    @param latest: 모델마다 가장 나중의 평가
    @param done: 모델마다 가장 나중에 끝난 평가
    @param jobs: 돌리는 중인 평가의 작업(평가 번호로 찾음)
    """

    baseline: ModelRow | None
    candidates: list[ModelRow]
    latest: Mapping[uuid.UUID, EvalRunRow]
    done: Mapping[uuid.UUID, EvalRunRow]
    jobs: Mapping[uuid.UUID, JobRow]

    def baseline_scores(self) -> tuple[SetScore, ...] | None:
        """지금 모델의 끝난 평가의 점수. 평가한 적이 없으면 None"""
        if self.baseline is None:
            return None
        run = self.done.get(self.baseline.id)
        if run is None:
            return None
        return parse_set_scores(run.sets)

    def verdict_for(self, model: ModelRow) -> ReplaceVerdict | None:
        """모델을 지금 모델과 견준 판정. 두 모델의 가장 나중 평가가 모두 끝났을 때만 있습니다."""
        baseline_scores = self.baseline_scores()
        run = self.latest.get(model.id)
        if baseline_scores is None or run is None or run.status != EvalRunStatus.DONE.value:
            return None
        return judge_replacement(
            baseline_scores,
            parse_set_scores(run.sets),
            tokens_per_second=_tokens_per_second(model),
        )


def _not_found(model_id: uuid.UUID) -> ApiError:
    return ApiError(status.HTTP_404_NOT_FOUND, "model_not_found", f"없는 모델입니다: {model_id}")


def _tokens_per_second(model: ModelRow) -> float | None:
    """가져올 때 잰 초당 토큰 수를 읽습니다."""
    value = model.measurements.get(_TOKENS_PER_SECOND_KEY)
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    return float(value)


def _is_evaluable(model: ModelRow) -> bool:
    """
    시험 서버에 올려 평가할 수 있는 모델인지 봅니다.

    GGUF 대화 모델이거나 바탕 모델이 정해진 GGUF 어댑터이고, 사용 가능하며 파일이 있어야 합니다.
    """
    is_ready = model.status == ModelStatus.AVAILABLE.value and model.storage_key is not None
    return can_serve_chat(model) and is_ready


def _is_trained_result(model: ModelRow) -> bool:
    """밖에서 학습해 가져온 결과물인지(학습 결과물로 표시한 대화 모델, 어댑터)."""
    is_marked = model.origin_kind == OriginKind.EXTERNAL_TRAINING.value
    is_adapter = model.kind == ModelKind.ADAPTER.value
    return (is_marked or is_adapter) and _is_evaluable(model)


def _load_set_versions() -> dict[str, int]:
    """저장소에 든 평가 세트의 이름과 버전을 읽습니다."""
    return {set_id: load_eval_set(set_id).version for set_id in list_eval_set_ids()}


def _run_view(run: EvalRunRow, job: JobRow | None) -> EvalRunView:
    """평가 한 줄을 화면용으로 바꿉니다."""
    scores = parse_set_scores(run.sets)
    is_running = run.status == EvalRunStatus.RUNNING.value
    is_done = run.status == EvalRunStatus.DONE.value
    # 작업의 단계와 진행은 돌리는 중일 때만 보입니다.
    active_job = job if is_running else None
    return EvalRunView(
        id=run.id,
        status=EvalRunStatus(run.status),
        total=run.total,
        passed=run.passed,
        score=overall_score(scores) if is_done else None,
        sets=[
            EvalSetView(
                set_id=score.set_id,
                set_version=score.set_version,
                total=score.total,
                passed=score.passed,
                score=score.score,
            )
            for score in scores
        ],
        step=_STEPS.get(active_job.step or "") if active_job is not None else None,
        progress=active_job.progress if active_job is not None else None,
        cancel_requested=active_job.cancel_requested if active_job is not None else False,
        error_code=run.error_code,
        created_at=run.created_at,
        finished_at=run.finished_at,
    )


def _verdict_view(verdict: ReplaceVerdict | None) -> ReplaceVerdictView | None:
    """판정을 화면용으로 바꿉니다."""
    if verdict is None:
        return None
    worst_set: SetChangeView | None = None
    if verdict.worst_set is not None:
        worst_set = SetChangeView(
            set_id=verdict.worst_set.set_id,
            before=verdict.worst_set.before,
            after=verdict.worst_set.after,
            delta=verdict.worst_set.delta,
        )
    return ReplaceVerdictView(
        recommended=verdict.recommended,
        before=verdict.before,
        after=verdict.after,
        gain=verdict.gain,
        worst_set=worst_set,
        blockers=list(verdict.blockers),
    )


class ModelEvalService:
    """
    학습 결과물의 평가와 교체 서비스.

    @param session_factory: DB 세션을 만드는 공장
    @param slots: 자리와 배치 서비스. 교체와 되돌리기를 맡깁니다.
    @param set_versions: 지금 저장소에 든 평가 세트의 이름과 버전을 주는 함수
    @param now: 지금 시각(UTC)을 주는 함수
    """

    def __init__(
        self,
        *,
        session_factory: SessionFactory,
        slots: SlotService,
        set_versions: Callable[[], dict[str, int]] | None = None,
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._session_factory = session_factory
        self._slots = slots
        self._set_versions = set_versions if set_versions is not None else _load_set_versions
        self._now = now

    async def get_board(self) -> EvalBoardView:
        """지금 모델, 가져온 학습 결과물, 그 평가와 판정, 되돌리기 가능 여부를 내줍니다."""
        snapshot = await self._read()
        previous = await self._slots.find_rollback_model(EVAL_SLOT)

        baseline: EvalModelView | None = None
        if snapshot.baseline is not None:
            baseline = self._model_view(snapshot, snapshot.baseline, with_verdict=False)
        candidates = [
            self._model_view(snapshot, model, with_verdict=True) for model in snapshot.candidates
        ]
        is_running = any(
            run.status == EvalRunStatus.RUNNING.value for run in snapshot.latest.values()
        )
        return EvalBoardView(
            baseline=baseline,
            candidates=candidates,
            rollback=RollbackView(
                available=previous is not None,
                model_id=previous.id if previous is not None else None,
                model_name=previous.name if previous is not None else None,
            ),
            criteria=_CRITERIA,
            is_running=is_running,
        )

    async def request(self, model_id: uuid.UUID) -> EvalBoardView:
        """
        모델의 평가를 작업으로 등록합니다. 지금 모델의 점수가 없거나 평가 세트가 그 뒤에 바뀌었으면
        견줄 수 있도록 지금 모델의 평가도 함께 등록합니다.

        @param model_id: 평가할 모델
        @raises ApiError 없는 모델(404), 평가할 수 없는 모델이거나 이미 돌리는 중일 때(409)
        """
        async with session_scope(self._session_factory) as session:
            models = ModelsRepository(session)
            runs = EvalRunRepository(session)
            model = await models.get(model_id)
            if model is None:
                raise _not_found(model_id)
            if not _is_evaluable(model):
                raise ApiError(
                    status.HTTP_409_CONFLICT,
                    "eval_unsupported_model",
                    "사용 가능한 GGUF 대화 모델만 평가할 수 있습니다",
                )
            if await runs.has_running(model_id):
                raise ApiError(
                    status.HTTP_409_CONFLICT, "eval_in_progress", "이미 평가하는 중입니다"
                )

            # 지금 모델을 먼저 넣어, 새 모델의 평가가 끝났을 때 견줄 점수가 있게 합니다.
            targets: list[ModelRow] = []
            baseline = (await models.get_slot(OperatingMode.NORMAL, EVAL_SLOT)).model
            is_other_model = baseline is not None and baseline.id != model.id
            if baseline is not None and is_other_model:
                needs_eval = await self._needs_baseline_eval(runs, baseline)
                targets.extend([baseline] if needs_eval else [])
            targets.append(model)

            # 평가와 작업을 한 트랜잭션에 넣어, 하나만 남는 일이 없게 합니다.
            jobs = JobsRepository(session)
            for target in targets:
                run = await runs.create(target.id, dataset_version=target.dataset_version)
                job = await jobs.create(JobKind.MODEL_EVAL, {EVAL_RUN_ID_PAYLOAD_KEY: str(run.id)})
                await runs.set_job(run.id, job.id)
        return await self.get_board()

    async def cancel(self, model_id: uuid.UUID) -> EvalBoardView:
        """
        모델의 돌리는 중인 평가를 멈춥니다. 기다리던 작업은 바로, 실행 중인 작업은 다음 항목에서 멈춥니다.

        @param model_id: 평가를 멈출 모델
        @raises ApiError 없는 모델(404)
        """
        async with session_scope(self._session_factory) as session:
            if await ModelsRepository(session).get(model_id) is None:
                raise _not_found(model_id)
            runs = EvalRunRepository(session)
            run = (await runs.latest_for_models([model_id])).get(model_id)
            if run is not None:
                await self._cancel_run(session, run)
        return await self.get_board()

    async def cancel_job(self, payload: Mapping[str, object]) -> None:
        """
        작업 창에서 평가 작업을 취소할 때, 그 작업이 돌리던 평가를 멈춥니다.
        모델 창의 평가 취소와 같은 길이라 평가의 기록에도 취소로 남습니다.

        @param payload: 작업에 넘긴 값(돌리던 평가의 번호가 들어 있음)
        """
        raw = payload.get(EVAL_RUN_ID_PAYLOAD_KEY)
        try:
            eval_run_id = uuid.UUID(str(raw))
        except ValueError:
            return
        async with session_scope(self._session_factory) as session:
            run = await EvalRunRepository(session).get(eval_run_id)
            if run is not None:
                await self._cancel_run(session, run)

    async def _cancel_run(self, session: AsyncSession, run: EvalRunRow) -> None:
        """돌리는 중인 평가 하나를 멈춥니다. 돌리는 중이 아니면 아무것도 하지 않습니다."""
        if run.status != EvalRunStatus.RUNNING.value:
            return
        jobs = JobsRepository(session)
        job = await jobs.get(run.job_id) if run.job_id is not None else None
        if job is not None:
            await jobs.request_cancel(job.id)
            await session.refresh(job)
        # 작업이 이미 끝났거나 아무도 집어 가지 않았으면, 뒷정리할 처리기가 없으므로 여기서 실패로 적습니다.
        if job is None or JobStatus(job.status) in FINISHED_JOB_STATUSES:
            await EvalRunRepository(session).mark_failed(
                run.id, _CANCELLED_CODE, finished_at=self._now()
            )

    async def replace(self, model_id: uuid.UUID) -> EvalBoardView:
        """
        지금 대화에 쓰는 모델을 새 모델로 바꿉니다. 교체 조건을 만족할 때만 바꿉니다.
        조건을 만족하지 않는 모델을 쓰려면 자리 배정에서 직접 고릅니다.

        @param model_id: 새로 쓸 모델
        @raises ApiError 없는 모델(404), 교체 조건을 만족하지 않거나 GPU 메모리 예산을 넘을 때(409)
        """
        snapshot = await self._read()
        model = next((item for item in snapshot.candidates if item.id == model_id), None)
        if model is None:
            raise _not_found(model_id)

        verdict = snapshot.verdict_for(model)
        if snapshot.baseline is None or verdict is None or not verdict.recommended:
            raise ApiError(
                status.HTTP_409_CONFLICT,
                "replace_not_recommended",
                "교체 조건을 만족하지 않는 모델입니다",
            )
        await self._slots.swap_model(EVAL_SLOT, snapshot.baseline.id, model.id)
        return await self.get_board()

    async def rollback(self) -> EvalBoardView:
        """
        대화 모델을 가장 나중에 바꾸기 전의 것으로 되돌립니다.

        @raises ApiError 되돌릴 이전 모델이 없거나 GPU 메모리 예산을 넘을 때(409)
        """
        await self._slots.rollback(EVAL_SLOT)
        return await self.get_board()

    # ── 안쪽 ─────────────────────────────────────────────

    async def _read(self) -> _Snapshot:
        """지금 모델, 학습 결과물, 그 평가와 작업을 한 번에 읽습니다."""
        async with session_scope(self._session_factory) as session:
            models = ModelsRepository(session)
            baseline = (await models.get_slot(OperatingMode.NORMAL, EVAL_SLOT)).model
            baseline_id = baseline.id if baseline is not None else None
            candidates = [
                model
                for model in await models.list_all()
                if _is_trained_result(model) and model.id != baseline_id
            ]

            model_ids = [model.id for model in candidates]
            if baseline_id is not None:
                model_ids.append(baseline_id)
            runs = EvalRunRepository(session)
            latest = await runs.latest_for_models(model_ids)
            done = await runs.latest_for_models(model_ids, status=EvalRunStatus.DONE)

            # 돌리는 중인 평가만 작업의 단계와 진행을 읽습니다.
            jobs_repository = JobsRepository(session)
            jobs: dict[uuid.UUID, JobRow] = {}
            for run in latest.values():
                if run.status != EvalRunStatus.RUNNING.value or run.job_id is None:
                    continue
                job = await jobs_repository.get(run.job_id)
                if job is not None:
                    jobs[run.id] = job
        return _Snapshot(
            baseline=baseline, candidates=candidates, latest=latest, done=done, jobs=jobs
        )

    @staticmethod
    def _model_view(snapshot: _Snapshot, model: ModelRow, *, with_verdict: bool) -> EvalModelView:
        """모델과 그 평가를 화면용으로 바꿉니다."""
        run = snapshot.latest.get(model.id)
        verdict = snapshot.verdict_for(model) if with_verdict else None
        return EvalModelView(
            model_id=model.id,
            name=model.name,
            version=model.version,
            base_model=model.base_model,
            dataset_version=model.dataset_version,
            tokens_per_second=_tokens_per_second(model),
            run=_run_view(run, snapshot.jobs.get(run.id)) if run is not None else None,
            verdict=_verdict_view(verdict),
        )

    async def _needs_baseline_eval(self, runs: EvalRunRepository, baseline: ModelRow) -> bool:
        """지금 모델을 다시 평가해야 하는지 봅니다. 견줄 점수가 없거나 세트가 바뀌었을 때입니다."""
        if not _is_evaluable(baseline):
            return False
        if await runs.has_running(baseline.id):
            return False
        done = (await runs.latest_for_models([baseline.id], status=EvalRunStatus.DONE)).get(
            baseline.id
        )
        if done is None:
            return True
        evaluated = {score.set_id: score.set_version for score in parse_set_scores(done.sets)}
        return evaluated != self._set_versions()
