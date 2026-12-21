"""
@file test_model_eval_handler.py
@description 모델 평가 처리기가 모델을 시험 서버에 올려 세트를 돌리고 점수를 남기는지, 실패와 취소를 남기는지 실제 PostgreSQL로 확인합니다.
@module scheduler.tests.test_model_eval_handler

작업 실행기를 거쳐 돌리므로 끝까지 돌리지 못한 평가의 뒷정리까지 함께 봅니다.
시험 서버는 가짜로, 엔진은 대본대로 답하는 엔진으로 바꿔 끼웁니다.
"""

import contextlib
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable, Sequence
from datetime import UTC, datetime
from typing import Any

import pytest
from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncEngine

from eval.cases import EvalSet
from harness.engines.errors import EngineUnavailableError
from harness.engines.ports import ChatEngine, Finished, FinishReason, ToolCallDelta
from harness.engines.profile import ModelProfile
from harness.engines.scripted import Script, ScriptedEngine, text_script
from scheduler.gpu.manager import TrialLoadError, TrialServer
from scheduler.gpu.plan import ModelSource
from scheduler.jobs.model_eval.handler import ModelEvalHandler
from scheduler.jobs.runner import JobRunner
from shared.config.settings import JobQueueSettings
from shared.db.engine import SessionFactory, create_session_factory, session_scope
from shared.db.repositories.eval_run_repository import EvalRunRepository
from shared.db.repositories.jobs_repository import JobsRepository
from shared.db.repositories.models_repository import ModelsRepository
from shared.db.tables.jobs import JobRow
from shared.db.tables.models import EvalRunRow, ModelRow
from shared.domain.evals import (
    EVAL_RUN_ID_PAYLOAD_KEY,
    MODEL_EVAL_STEPS,
    EvalRunStatus,
)
from shared.domain.jobs import JobEventKind, JobKind, JobStatus
from shared.domain.models import ModelFormat, ModelKind, ModelStatus, OriginKind
from shared.storage.keys import model_file_key

pytestmark = pytest.mark.db

_NOW = datetime(2026, 12, 4, 3, 0, tzinfo=UTC)
_SET_NOW = "2026-11-26T21:14:00+09:00"
_TRIAL_SERVER = TrialServer(
    base_url="http://127.0.0.1:8109", load_seconds=10.0, gpu_memory_mb=21000
)

_CHAT_SET = EvalSet.model_validate(
    {
        "id": "chat",
        "version": 2,
        "now": _SET_NOW,
        "cases": [
            {"id": "greet", "input": "안녕"},
            {"id": "capital", "input": "수도는?", "checks": {"contains_any": ["서울"]}},
        ],
    }
)
_TOOL_SET = EvalSet.model_validate(
    {
        "id": "tools",
        "version": 1,
        "now": _SET_NOW,
        "tools": [{"name": "web_search", "description": "웹에서 찾습니다.", "result": "맑음, 3도"}],
        "cases": [
            {"id": "weather", "input": "날씨 찾아 줘", "checks": {"calls_tool": ["web_search"]}},
        ],
    }
)


def _call(name: str) -> Script:
    return [
        ToolCallDelta(index=0, id="call_1", name=name, arguments="{}"),
        Finished(reason=FinishReason.TOOL_CALLS),
    ]


class _Launcher:
    """시험 서버를 띄운 척하는 가짜 GPU 관리자."""

    def __init__(self) -> None:
        self.configured = True
        self.error: Exception | None = None
        self.sources: list[ModelSource] = []
        self.active = 0

    @property
    def is_configured(self) -> bool:
        return self.configured

    @contextlib.asynccontextmanager
    async def trial(self, source: ModelSource) -> AsyncIterator[TrialServer]:
        self.sources.append(source)
        if self.error is not None:
            raise self.error
        self.active += 1
        try:
            yield _TRIAL_SERVER
        finally:
            self.active -= 1


class _Rig:
    """처리기와 가짜 준비물을 한데 묶은 시험대."""

    def __init__(self, session_factory: SessionFactory) -> None:
        self.session_factory = session_factory
        self.launcher = _Launcher()
        self.scripts: list[Script] = []
        self.eval_sets: Sequence[EvalSet] = (_CHAT_SET, _TOOL_SET)
        self.opened: list[tuple[str, str, str]] = []
        self.engine: ScriptedEngine | None = None
        self.on_open: Callable[[], Awaitable[None]] | None = None
        handler = ModelEvalHandler(
            session_factory=session_factory,
            launcher=self.launcher,
            engine_factory=self._open_engine,
            eval_sets=lambda: self.eval_sets,
            now=lambda: _NOW,
        )
        self.runner = JobRunner(
            session_factory=session_factory,
            handlers=[handler],
            settings=JobQueueSettings(poll_seconds=0.01, heartbeat_seconds=30, _env_file=None),
        )

    @contextlib.asynccontextmanager
    async def _open_engine(
        self, base_url: str, profile: ModelProfile, model_alias: str
    ) -> AsyncIterator[ChatEngine]:
        self.opened.append((base_url, profile.id, model_alias))
        if self.on_open is not None:
            await self.on_open()
        self.engine = ScriptedEngine(profile, self.scripts)
        yield self.engine

    async def add_run(
        self,
        *,
        kind: ModelKind = ModelKind.CHAT,
        capabilities: dict[str, Any] | None = None,
        profile_id: str | None = "gemma-4",
        dataset_version: str | None = "v0003",
        base_model_id: uuid.UUID | None = None,
    ) -> tuple[uuid.UUID, uuid.UUID]:
        """평가할 모델과 평가, 그 작업을 등록합니다."""
        async with session_scope(self.session_factory) as session:
            models = ModelsRepository(session)
            model = await models.add(
                ModelRow(
                    name=f"eval-{uuid.uuid4().hex[:8]}",
                    version="1",
                    kind=kind.value,
                    model_format=ModelFormat.GGUF.value,
                    origin_kind=OriginKind.EXTERNAL_TRAINING.value,
                    origin_ref="friday-lora.gguf",
                    dataset_version=dataset_version,
                    base_model_id=base_model_id,
                    capabilities=capabilities or {},
                    status=ModelStatus.AVAILABLE.value,
                )
            )
            await models.update_fields(
                model.id, storage_key=str(model_file_key(str(model.id), "gguf"))
            )
            if profile_id is not None:
                await models.link_profile(model.id, profile_id)
            runs = EvalRunRepository(session)
            run = await runs.create(model.id, dataset_version=dataset_version)
            job = await JobsRepository(session).create(
                JobKind.MODEL_EVAL, {EVAL_RUN_ID_PAYLOAD_KEY: str(run.id)}
            )
            await runs.set_job(run.id, job.id)
            return model.id, run.id

    async def add_base(self, *, status: ModelStatus = ModelStatus.AVAILABLE) -> uuid.UUID:
        """어댑터를 얹을 바탕 모델(GGUF 대화 모델)을 등록합니다."""
        async with session_scope(self.session_factory) as session:
            models = ModelsRepository(session)
            base = await models.add(
                ModelRow(
                    name=f"base-{uuid.uuid4().hex[:8]}",
                    version="1",
                    kind=ModelKind.CHAT.value,
                    model_format=ModelFormat.GGUF.value,
                    origin_kind=OriginKind.LOCAL_FILE.value,
                    origin_ref="base.gguf",
                    capabilities={"gguf": {"context_length": 8192}},
                    status=status.value,
                )
            )
            await models.update_fields(
                base.id, storage_key=str(model_file_key(str(base.id), "gguf"))
            )
            return base.id

    async def run_row(self, eval_run_id: uuid.UUID) -> EvalRunRow:
        async with session_scope(self.session_factory) as session:
            row = await EvalRunRepository(session).get(eval_run_id)
            assert row is not None
            return row

    async def job(self) -> JobRow:
        async with session_scope(self.session_factory) as session:
            jobs = await JobsRepository(session).list_recent(kind=JobKind.MODEL_EVAL, limit=1)
            return jobs[0]

    async def steps(self) -> list[str]:
        """작업이 들어선 단계를 차례로 내줍니다."""
        job = await self.job()
        async with session_scope(self.session_factory) as session:
            events = await JobsRepository(session).list_events(job.id)
            return [event.message for event in events if event.kind == JobEventKind.STEP.value]


@pytest.fixture
async def rig(db_engine: AsyncEngine) -> AsyncIterator[_Rig]:
    session_factory = create_session_factory(db_engine)
    async with session_scope(session_factory) as session:
        await session.execute(delete(JobRow))
    yield _Rig(session_factory)


async def test_eval_runs_every_set_and_records_the_scores(rig: _Rig) -> None:
    model_id, run_id = await rig.add_run(capabilities={"gguf": {"context_length": 4096}})
    rig.scripts = [
        text_script("안녕하세요."),
        text_script("부산입니다."),
        _call("web_search"),
        text_script("오늘은 맑고 3도예요."),
    ]

    assert await rig.runner.run_once() is True

    run = await rig.run_row(run_id)
    job = await rig.job()
    assert job.status == JobStatus.SUCCEEDED.value
    assert await rig.steps() == [step.value for step in MODEL_EVAL_STEPS]
    assert (run.status, run.error_code) == (EvalRunStatus.DONE.value, None)
    assert (run.total, run.passed) == (3, 2)
    assert (run.profile_id, run.dataset_version) == ("gemma-4", "v0003")
    assert run.spec_label is not None and run.spec_label.startswith("chat_main")
    assert run.finished_at == _NOW
    assert run.job_id == job.id
    assert run.sets == [
        {
            "set_id": "chat",
            "set_version": 2,
            "total": 2,
            "passed": 1,
            "score": 0.5,
            "failed_cases": [{"case_id": "capital", "checks": ["contains_any"]}],
        },
        {
            "set_id": "tools",
            "set_version": 1,
            "total": 1,
            "passed": 1,
            "score": 1.0,
            "failed_cases": [],
        },
    ]

    # 모델은 파일에 적힌 길이까지만 컨텍스트를 잡아 한 번 올리고, 다 쓰면 내립니다.
    assert rig.launcher.sources == [
        ModelSource(
            model_id=str(model_id),
            storage_key=str(model_file_key(str(model_id), "gguf")),
            context_size=4096,
        )
    ]
    assert rig.launcher.active == 0
    assert rig.opened == [(_TRIAL_SERVER.base_url, "gemma-4", str(model_id))]


async def test_tool_sets_offer_their_mock_tools_to_the_model(rig: _Rig) -> None:
    await rig.add_run()
    rig.eval_sets = (_TOOL_SET,)
    rig.scripts = [_call("web_search"), text_script("오늘은 맑고 3도예요.")]

    await rig.runner.run_once()

    assert rig.engine is not None
    offered = [tool.name for tool in rig.engine.requests[0].tools]
    assert offered == ["web_search"]


async def test_eval_stops_when_the_inference_server_goes_away(rig: _Rig) -> None:
    _, run_id = await rig.add_run()
    # 턴 실행기가 한 번 다시 부르므로, 두 번 모두 접속하지 못하게 합니다.
    failure = EngineUnavailableError("down")
    rig.scripts = [text_script("안녕하세요."), failure, failure]

    await rig.runner.run_once()

    run = await rig.run_row(run_id)
    job = await rig.job()
    assert job.status == JobStatus.FAILED.value
    assert (run.status, run.error_code) == (
        EvalRunStatus.FAILED.value,
        "eval_engine_unavailable",
    )
    assert (run.total, run.sets) == (0, [])
    assert rig.launcher.active == 0


@pytest.mark.parametrize("code", ["trial_load_failed", "trial_load_timeout"])
async def test_trial_load_failure_is_recorded_with_its_code(rig: _Rig, code: str) -> None:
    _, run_id = await rig.add_run()
    rig.launcher.error = TrialLoadError(code)

    await rig.runner.run_once()

    run = await rig.run_row(run_id)
    assert (run.status, run.error_code) == (EvalRunStatus.FAILED.value, code)
    assert rig.opened == []


async def test_eval_fails_when_inference_server_is_not_configured(rig: _Rig) -> None:
    _, run_id = await rig.add_run()
    rig.launcher.configured = False

    await rig.runner.run_once()

    run = await rig.run_row(run_id)
    assert (run.status, run.error_code) == (EvalRunStatus.FAILED.value, "engine_not_configured")
    assert rig.launcher.sources == []


async def test_an_adapter_is_evaluated_on_top_of_its_base_model(rig: _Rig) -> None:
    base_id = await rig.add_base()
    adapter_id, run_id = await rig.add_run(kind=ModelKind.ADAPTER, base_model_id=base_id)
    rig.scripts = [
        text_script("안녕하세요."),
        text_script("서울입니다."),
        _call("web_search"),
        text_script("오늘은 맑고 3도예요."),
    ]

    await rig.runner.run_once()

    run = await rig.run_row(run_id)
    assert (run.status, run.total, run.passed) == (EvalRunStatus.DONE.value, 3, 3)
    # 바탕 모델의 파일을 올리고 어댑터를 얹습니다. 컨텍스트는 바탕 모델의 파일을 따릅니다.
    assert rig.launcher.sources == [
        ModelSource(
            model_id=str(adapter_id),
            storage_key=str(model_file_key(str(base_id), "gguf")),
            context_size=8192,
            adapter_storage_key=str(model_file_key(str(adapter_id), "gguf")),
        )
    ]
    assert rig.opened == [(_TRIAL_SERVER.base_url, "gemma-4", str(adapter_id))]


async def test_an_adapter_whose_base_is_archived_is_not_evaluated(rig: _Rig) -> None:
    base_id = await rig.add_base(status=ModelStatus.ARCHIVED)
    _, run_id = await rig.add_run(kind=ModelKind.ADAPTER, base_model_id=base_id)

    await rig.runner.run_once()

    run = await rig.run_row(run_id)
    assert (run.status, run.error_code) == (EvalRunStatus.FAILED.value, "adapter_base_unavailable")
    assert rig.launcher.sources == []


async def test_models_that_cannot_be_served_are_not_evaluated(rig: _Rig) -> None:
    # 바탕 모델을 정하지 않은 어댑터는 올릴 수 없습니다.
    _, run_id = await rig.add_run(kind=ModelKind.ADAPTER)

    await rig.runner.run_once()

    run = await rig.run_row(run_id)
    assert (run.status, run.error_code) == (EvalRunStatus.FAILED.value, "eval_unsupported_model")
    assert rig.launcher.sources == []


async def test_cancel_request_stops_the_eval_between_cases(rig: _Rig) -> None:
    _, run_id = await rig.add_run()
    rig.scripts = [text_script("안녕하세요."), text_script("서울입니다.")]

    async def cancel_now() -> None:
        job = await rig.job()
        async with session_scope(rig.session_factory) as session:
            assert await JobsRepository(session).request_cancel(job.id) is True

    # 모델을 올린 뒤에 들어온 취소 요청은 첫 항목의 진행을 적을 때 읽습니다.
    rig.on_open = cancel_now

    await rig.runner.run_once()

    run = await rig.run_row(run_id)
    job = await rig.job()
    assert job.status == JobStatus.CANCELLED.value
    assert (run.status, run.error_code) == (EvalRunStatus.FAILED.value, "eval_cancelled")
    assert rig.engine is not None and len(rig.engine.requests) == 1
    assert rig.launcher.active == 0


async def test_latest_run_per_model_is_read_by_status(rig: _Rig) -> None:
    model_id, first_id = await rig.add_run()
    rig.eval_sets = (_CHAT_SET,)
    rig.scripts = [text_script("안녕하세요."), text_script("서울입니다.")]
    await rig.runner.run_once()

    # 같은 모델에 평가를 하나 더 등록하면, 끝난 것만 볼 때는 앞의 것이 나옵니다.
    async with session_scope(rig.session_factory) as session:
        runs = EvalRunRepository(session)
        second = await runs.create(model_id, dataset_version=None)
        assert await runs.has_running(model_id) is True
        latest = await runs.latest_for_models([model_id])
        done = await runs.latest_for_models([model_id], status=EvalRunStatus.DONE)

    assert latest[model_id].id == second.id
    assert done[model_id].id == first_id
    assert (done[model_id].total, done[model_id].passed) == (2, 2)
