"""
@file handler.py
@description 모델 평가(SCH-JOBS) — 모델을 시험 서버에 올려 평가 세트를 모두 돌리고 점수를 적습니다(TR-04, NF-17).
@module scheduler.jobs.model_eval.handler

올리기 → 평가 → 기록의 세 단계입니다. 대화에 쓰는 것과 같은 실행 명세(자리 chat_main), 같은 지시문,
같은 턴 실행기로 돌리므로 여기서 나온 점수는 자리에 넣었을 때의 동작을 잰 것입니다.
도구 호출 세트는 세트에 적어 둔 모의 도구로 돌립니다. 실제 도구는 부르지 않습니다.
평가하는 동안에는 GPU 관리자가 자리의 서버를 내려 두므로 대화를 할 수 없습니다.
"""

import logging
import time
import uuid
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from eval.cases import EvalSet, list_eval_set_ids, load_eval_set
from eval.mock_tools import mock_tools_of
from eval.runner import CaseResult, EvalRunner, SetReport
from harness.engines.ports import ChatEngine
from harness.engines.profile import ModelProfile
from harness.engines.profile_loader import load_profile_or_default, load_spec
from harness.loop.trace import StopReason
from harness.prompts.loader import SystemPrompt, build_system_prompt
from harness.spec import RunSpec
from scheduler.gpu.manager import EngineNotConfiguredError, TrialLoadError
from scheduler.gpu.plan import ModelSource
from scheduler.jobs.model_import.handler import TrialLauncher
from scheduler.jobs.ports import JobContext, JobError
from scheduler.jobs.trial_engine import EngineFactory
from shared.db.engine import SessionFactory, session_scope
from shared.db.repositories.eval_run_repository import EvalRunRepository
from shared.db.repositories.models_repository import (
    ModelsRepository,
    can_serve_chat,
    is_usable_base,
)
from shared.db.tables.models import ModelRow
from shared.domain.evals import (
    EVAL_RUN_ID_PAYLOAD_KEY,
    EVAL_SLOT,
    EvalRunStatus,
    ModelEvalStep,
)
from shared.domain.jobs import JobKind, JobStatus
from shared.storage.keys import InvalidStorageKeyError

logger = logging.getLogger(__name__)

_CANCELLED_CODE = "eval_cancelled"
_FAILED_CODE = "eval_failed"

# 단계가 시작될 때의 전체 진행 정도. 평가가 시간의 대부분을 씁니다.
_STEP_PROGRESS: dict[ModelEvalStep, float] = {
    ModelEvalStep.LOAD: 0.0,
    ModelEvalStep.EVALUATE: 0.1,
    ModelEvalStep.RECORD: 0.97,
}


@dataclass(frozen=True)
class _Target:
    """
    평가할 대상.

    @param eval_run_id: 평가 번호
    @param source: 시험 서버에 올릴 모델
    @param profile_id: 모델에 연결된 프로필. 없으면 None
    """

    eval_run_id: uuid.UUID
    source: ModelSource
    profile_id: str | None


@dataclass(frozen=True)
class _Setup:
    """평가에 쓰는 프로필, 실행 명세, 지시문."""

    profile: ModelProfile
    spec: RunSpec
    system_prompt: SystemPrompt


class ModelEvalHandler:
    """
    모델 평가 작업의 처리기.

    @param session_factory: DB 세션을 만드는 공장
    @param launcher: 모델을 시험 삼아 올리는 GPU 관리자
    @param engine_factory: 시험 서버에 붙는 엔진을 여는 함수
    @param eval_sets: 돌릴 평가 세트를 읽는 함수
    @param clock: 단조 증가 시계
    @param now: 지금 시각(UTC)을 주는 함수
    """

    kind = JobKind.MODEL_EVAL

    def __init__(
        self,
        *,
        session_factory: SessionFactory,
        launcher: TrialLauncher,
        engine_factory: EngineFactory,
        eval_sets: Callable[[], Sequence[EvalSet]] | None = None,
        clock: Callable[[], float] = time.monotonic,
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._session_factory = session_factory
        self._launcher = launcher
        self._engine_factory = engine_factory
        self._eval_sets = eval_sets if eval_sets is not None else _load_all_sets
        self._clock = clock
        self._now = now

    async def run(self, job: JobContext) -> dict[str, Any] | None:
        """
        모델 하나를 평가합니다.

        @param job: 작업의 손잡이
        @returns 작업에 남길 결과(평가 번호, 항목 수, 통과 수)
        @raises JobError 모델을 올리지 못했거나 추론 서버가 도중에 멈췄을 때
        """
        target = await self._load(job)
        setup = _setup_for(target.profile_id)
        eval_sets = list(self._eval_sets())
        if not eval_sets:
            raise JobError("eval_no_sets", "돌릴 평가 세트가 없습니다")

        await self._enter(job, ModelEvalStep.LOAD)
        reports = await self._evaluate(job, target, setup, eval_sets)

        await self._enter(job, ModelEvalStep.RECORD)
        total = sum(report.total for report in reports)
        passed = sum(report.passed for report in reports)
        async with session_scope(self._session_factory) as session:
            await EvalRunRepository(session).mark_done(
                target.eval_run_id,
                profile_id=setup.profile.id,
                spec_label=setup.spec.label,
                sets=[set_record(report) for report in reports],
                total=total,
                passed=passed,
                finished_at=self._now(),
            )

        logger.info("모델 평가를 마쳤습니다: %d개 가운데 %d개 통과", total, passed)
        return {"eval_run_id": str(target.eval_run_id), "total": total, "passed": passed}

    async def on_unfinished(
        self, job: JobContext, status: JobStatus, error_code: str | None
    ) -> None:
        """
        끝까지 돌리지 못한 평가를 실패로 남깁니다.

        @param job: 작업의 손잡이
        @param status: 끝난 상태(실패, 취소)
        @param error_code: 실패한 이유의 부호
        """
        eval_run_id = _eval_run_id_of(job)
        if eval_run_id is None:
            return

        code = error_code or _FAILED_CODE
        if status is JobStatus.CANCELLED:
            code = _CANCELLED_CODE

        async with session_scope(self._session_factory) as session:
            await EvalRunRepository(session).mark_failed(eval_run_id, code, finished_at=self._now())

    # ── 단계 ─────────────────────────────────────────────

    @staticmethod
    async def _enter(job: JobContext, step: ModelEvalStep) -> None:
        """단계에 들어섰음을 적습니다. 취소 요청이 있으면 여기서 멈춥니다."""
        await job.enter_step(step.value, progress=_STEP_PROGRESS[step])

    async def _load(self, job: JobContext) -> _Target:
        """작업의 값에서 평가와 모델을 찾고, 올릴 수 있는 모델인지 봅니다."""
        eval_run_id = _eval_run_id_of(job)
        if eval_run_id is None:
            raise JobError("eval_payload_invalid", "작업에 평가 번호가 없습니다")

        async with session_scope(self._session_factory) as session:
            run = await EvalRunRepository(session).get(eval_run_id)
            if run is None:
                raise JobError("eval_not_found", "돌릴 평가가 목록에 없습니다")
            if run.status == EvalRunStatus.DONE.value:
                raise JobError("eval_already_done", "이미 끝난 평가입니다")

            models = ModelsRepository(session)
            model = await models.get(run.model_id)
            if model is None:
                raise JobError("model_not_found", "평가할 모델이 등록부에 없습니다")
            if not can_serve_chat(model):
                raise JobError(
                    "eval_unsupported_model",
                    "GGUF 대화 모델과 바탕 모델이 정해진 GGUF 어댑터만 평가할 수 있습니다",
                )
            if model.storage_key is None:
                raise JobError("file_missing", "모델 파일이 없습니다")

            profile_id = (await models.get_profile_ids([model.id])).get(model.id)
            profile = load_profile_or_default(profile_id)
            source = await self._source_of(models, model, profile)
            return _Target(eval_run_id=eval_run_id, source=source, profile_id=profile_id)

    @staticmethod
    async def _source_of(
        models: ModelsRepository, model: ModelRow, profile: ModelProfile
    ) -> ModelSource:
        """
        시험 서버에 올릴 모델을 정합니다. 어댑터는 바탕 모델의 파일 위에 얹습니다.

        @raises JobError 파일이 없거나, 어댑터의 바탕 모델을 쓸 수 없을 때
        """
        if model.storage_key is None:
            raise JobError("file_missing", "모델 파일이 없습니다")
        if model.base_model_id is None:
            return ModelSource(
                model_id=str(model.id),
                storage_key=model.storage_key,
                context_size=_context_size(profile, model.capabilities),
            )

        base = await models.get(model.base_model_id)
        if base is None or base.storage_key is None or not is_usable_base(base):
            raise JobError("adapter_base_unavailable", "어댑터의 바탕 모델을 쓸 수 없습니다")
        return ModelSource(
            model_id=str(model.id),
            storage_key=base.storage_key,
            context_size=_context_size(profile, base.capabilities),
            adapter_storage_key=model.storage_key,
        )

    async def _evaluate(
        self, job: JobContext, target: _Target, setup: _Setup, eval_sets: Sequence[EvalSet]
    ) -> list[SetReport]:
        """모델을 시험 서버에 올리고 세트를 차례로 돌립니다."""
        if not self._launcher.is_configured:
            raise JobError(
                "engine_not_configured",
                "추론 서버의 실행 파일이 설정되지 않아 모델을 올릴 수 없습니다",
            )

        case_total = sum(len(eval_set.cases) for eval_set in eval_sets)
        reports: list[SetReport] = []
        try:
            async with (
                self._launcher.trial(target.source) as server,
                self._engine_factory(
                    server.base_url, setup.profile, target.source.model_id
                ) as engine,
            ):
                await self._enter(job, ModelEvalStep.EVALUATE)
                done = 0
                for eval_set in eval_sets:
                    results: list[CaseResult] = []
                    runner = self._runner_for(engine, setup, eval_set)
                    for case in eval_set.cases:
                        result = await runner.run_case(eval_set, case)
                        if result.stop_reason is StopReason.ENGINE_UNAVAILABLE:
                            # 서버가 멈추면 남은 항목이 모두 틀린 것으로 적히므로 평가를 그만둡니다.
                            raise JobError(
                                "eval_engine_unavailable", "평가하는 중에 추론 서버가 멈췄습니다"
                            )
                        results.append(result)
                        done += 1
                        await job.report_progress(_progress_at(done, case_total))
                    reports.append(
                        SetReport(
                            set_id=eval_set.id,
                            set_version=eval_set.version,
                            spec_label=setup.spec.label,
                            profile_id=setup.profile.id,
                            results=tuple(results),
                        )
                    )
                    await job.log(
                        "평가 세트를 돌렸습니다.",
                        {
                            "set_id": eval_set.id,
                            "total": len(results),
                            "passed": reports[-1].passed,
                        },
                    )
        except EngineNotConfiguredError as error:
            raise JobError("engine_not_configured", "추론 서버가 설정되지 않았습니다") from error
        except TrialLoadError as error:
            raise JobError(error.code, "모델을 시험 삼아 올리지 못했습니다") from error
        except InvalidStorageKeyError as error:
            raise JobError("file_missing", "모델 파일의 저장 키가 맞지 않습니다") from error
        return reports

    def _runner_for(self, engine: ChatEngine, setup: _Setup, eval_set: EvalSet) -> EvalRunner:
        """세트 하나를 돌릴 평가 실행기를 만듭니다. 세트에 모의 도구가 있으면 그것을 붙입니다."""
        return EvalRunner(
            slot=EVAL_SLOT,
            engine=engine,
            spec=setup.spec,
            system_prompt=setup.system_prompt,
            tools=mock_tools_of(eval_set),
            clock=self._clock,
        )


def set_record(report: SetReport) -> dict[str, Any]:
    """
    세트 하나의 결과를 평가 기록에 남길 모양으로 바꿉니다. 모델의 답은 남기지 않습니다.

    @param report: 세트의 결과
    @returns 세트 이름과 버전, 항목 수, 통과 수, 점수, 통과하지 못한 항목과 어긴 규칙
    """
    failed_cases = [
        {"case_id": result.case_id, "checks": [failure.check for failure in result.failures]}
        for result in report.results
        if not result.passed
    ]
    return {
        "set_id": report.set_id,
        "set_version": report.set_version,
        "total": report.total,
        "passed": report.passed,
        "score": round(report.score, 4),
        "failed_cases": failed_cases,
    }


def _setup_for(profile_id: str | None) -> _Setup:
    """모델의 프로필로 평가 자리의 실행 명세와 지시문을 읽습니다."""
    profile = load_profile_or_default(profile_id)
    spec = load_spec(EVAL_SLOT, profile.id)
    return _Setup(profile=profile, spec=spec, system_prompt=build_system_prompt(spec, profile))


def _context_size(profile: ModelProfile, capabilities: dict[str, Any]) -> int:
    """올릴 때의 컨텍스트 길이. 파일에 적힌 길이가 더 짧으면 그것을 따릅니다."""
    context_size = profile.context.operating
    gguf = capabilities.get("gguf")
    if not isinstance(gguf, dict):
        return context_size
    file_length = gguf.get("context_length")
    if isinstance(file_length, int) and file_length > 0:
        return min(context_size, file_length)
    return context_size


def _progress_at(done: int, total: int) -> float:
    """돌린 항목 수를 평가 단계 안의 전체 진행 정도로 바꿉니다."""
    start = _STEP_PROGRESS[ModelEvalStep.EVALUATE]
    end = _STEP_PROGRESS[ModelEvalStep.RECORD]
    if total <= 0:
        return end
    return start + (end - start) * (done / total)


def _eval_run_id_of(job: JobContext) -> uuid.UUID | None:
    """작업의 값에서 평가 번호를 꺼냅니다."""
    raw = job.payload.get(EVAL_RUN_ID_PAYLOAD_KEY)
    if not isinstance(raw, str):
        return None
    try:
        return uuid.UUID(raw)
    except ValueError:
        return None


def _load_all_sets() -> list[EvalSet]:
    """저장소에 든 평가 세트를 모두 읽습니다."""
    return [load_eval_set(set_id) for set_id in list_eval_set_ids()]
