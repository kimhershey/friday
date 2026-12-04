"""
@file test_model_evals.py
@description 학습 결과물의 평가 요청, 교체 판정, 교체, 되돌리기 API(SVC-MODEL-05)를 실제 PostgreSQL로 확인합니다(TR-04).
@module backend.tests.test_model_evals

평가를 실제로 돌리는 일은 작업 실행기의 몫이라, 여기서는 작업이 등록되는지와 끝난 평가의 점수로
판정과 교체가 맞게 되는지를 봅니다. 일반 모드의 chat_main 자리는 테스트가 끝나면 원래대로 돌려놓습니다.
"""

import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy.ext.asyncio import AsyncEngine

from backend.app.core.app import create_app
from backend.tests.conftest import WEB_TOKEN, build_test_settings
from eval.cases import list_eval_set_ids, load_eval_set
from shared.config.settings import GpuSettings
from shared.db.engine import create_session_factory, session_scope
from shared.db.repositories.eval_run_repository import EvalRunRepository
from shared.db.repositories.jobs_repository import JobsRepository
from shared.db.repositories.models_repository import ModelsRepository
from shared.db.tables.models import ModelRow
from shared.domain.evals import EVAL_RUN_ID_PAYLOAD_KEY
from shared.domain.gpu_budget import MEASURED_GPU_MEMORY_KEY
from shared.domain.jobs import JobKind
from shared.domain.models import ModelFormat, ModelKind, ModelStatus, OriginKind
from shared.domain.operating_mode import OperatingMode
from shared.protocol.service_token import build_authorization_value
from shared.storage.keys import model_file_key
from shared.storage.local_file_storage import LocalFileStorage

pytestmark = pytest.mark.db

_HEADERS = {"Authorization": build_authorization_value(WEB_TOKEN)}
_NORMAL = OperatingMode.NORMAL.value
_SLOT = "chat_main"
_NOW = datetime(2026, 12, 4, 3, 0, tzinfo=UTC)


def _sets(chat: int, tools: int, *, chat_version: int = 1) -> list[dict[str, Any]]:
    """대화 세트 100개와 도구 호출 세트 100개의 결과를 만듭니다."""
    return [
        {"set_id": "chat", "set_version": chat_version, "total": 100, "passed": chat},
        {"set_id": "tools", "set_version": 1, "total": 100, "passed": tools},
    ]


def _repository_sets() -> list[dict[str, Any]]:
    """저장소에 든 평가 세트를 모두 통과한 결과를 만듭니다."""
    records: list[dict[str, Any]] = []
    for set_id in list_eval_set_ids():
        eval_set = load_eval_set(set_id)
        count = len(eval_set.cases)
        records.append(
            {"set_id": set_id, "set_version": eval_set.version, "total": count, "passed": count}
        )
    return records


@pytest.fixture
def app(db_engine: AsyncEngine, tmp_path: Path) -> FastAPI:
    settings = build_test_settings(
        gpu=GpuSettings(total_memory_mb=32768, budget_normal_mb=28672, _env_file=None)
    )
    return create_app(settings, engine=db_engine, storage=LocalFileStorage(tmp_path))


@pytest.fixture
async def client(app: FastAPI) -> AsyncIterator[httpx.AsyncClient]:
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(
        transport=transport, base_url="http://backend.test", headers=_HEADERS
    ) as http_client:
        yield http_client


@pytest.fixture(autouse=True)
async def keep_chat_slot(db_engine: AsyncEngine) -> AsyncIterator[None]:
    """일반 모드의 chat_main 자리를 테스트가 끝나면 원래대로 돌려놓습니다."""
    session_factory = create_session_factory(db_engine)
    async with session_scope(session_factory) as session:
        before = (await ModelsRepository(session).get_slot(OperatingMode.NORMAL, _SLOT)).model
        before_id = before.id if before is not None else None
    yield
    async with session_scope(session_factory) as session:
        await ModelsRepository(session).assign_slot(
            OperatingMode.NORMAL, _SLOT, before_id, budget={}
        )


async def _add_model(
    db_engine: AsyncEngine,
    *,
    origin: OriginKind = OriginKind.EXTERNAL_TRAINING,
    kind: ModelKind = ModelKind.CHAT,
    measured_mb: int = 4000,
    tokens_per_second: float | None = 25.0,
    dataset_version: str | None = "v0003",
    base_model_id: str | None = None,
) -> str:
    """등록부에 사용 가능한 모델 하나를 바로 넣습니다."""
    measurements: dict[str, Any] = {MEASURED_GPU_MEMORY_KEY: measured_mb}
    if tokens_per_second is not None:
        measurements["tokens_per_second"] = tokens_per_second
    async with session_scope(create_session_factory(db_engine)) as session:
        models = ModelsRepository(session)
        model = await models.add(
            ModelRow(
                name=f"eval-{uuid.uuid4().hex[:8]}",
                version="1",
                kind=kind.value,
                model_format=ModelFormat.GGUF.value,
                origin_kind=origin.value,
                origin_ref="model.gguf",
                size_bytes=1024,
                dataset_version=dataset_version,
                base_model_id=uuid.UUID(base_model_id) if base_model_id is not None else None,
                measurements=measurements,
                status=ModelStatus.AVAILABLE.value,
            )
        )
        await models.update_fields(model.id, storage_key=str(model_file_key(str(model.id), "gguf")))
        return str(model.id)


async def _finish_eval(db_engine: AsyncEngine, model_id: str, sets: list[dict[str, Any]]) -> None:
    """작업 실행기가 한 것처럼, 모델의 끝난 평가를 적어 둡니다."""
    async with session_scope(create_session_factory(db_engine)) as session:
        runs = EvalRunRepository(session)
        run = await runs.create(uuid.UUID(model_id), dataset_version=None)
        await runs.mark_done(
            run.id,
            profile_id="default",
            spec_label="chat_main v1",
            sets=sets,
            total=sum(int(item["total"]) for item in sets),
            passed=sum(int(item["passed"]) for item in sets),
            finished_at=_NOW,
        )


async def _eval_jobs(db_engine: AsyncEngine, run_ids: set[str]) -> list[str]:
    """평가 번호들에 걸린 작업의 상태를 내줍니다."""
    async with session_scope(create_session_factory(db_engine)) as session:
        jobs = await JobsRepository(session).list_recent(kind=JobKind.MODEL_EVAL, limit=50)
        return [job.status for job in jobs if job.payload.get(EVAL_RUN_ID_PAYLOAD_KEY) in run_ids]


async def _use(client: httpx.AsyncClient, model_id: str | None) -> None:
    """일반 모드의 chat_main 자리에 모델을 꽂습니다."""
    response = await client.put(f"/models/slots/{_NORMAL}", json={"assignments": {_SLOT: model_id}})
    assert response.status_code == 200, response.text


async def _chat_model(client: httpx.AsyncClient) -> str | None:
    board = (await client.get(f"/models/slots/{_NORMAL}")).json()
    slot = next(item for item in board["slots"] if item["name"] == _SLOT)
    model_id: str | None = slot["model_id"]
    return model_id


def _candidate(board: dict[str, Any], model_id: str) -> dict[str, Any]:
    found: dict[str, Any] = next(
        item for item in board["candidates"] if item["model_id"] == model_id
    )
    return found


async def test_board_needs_the_service_token(app: FastAPI) -> None:
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://backend.test") as browser:
        response = await browser.get("/models/evals")

    assert response.status_code == 401


async def test_board_lists_trained_results_apart_from_the_model_in_use(
    client: httpx.AsyncClient, db_engine: AsyncEngine
) -> None:
    current = await _add_model(db_engine, origin=OriginKind.URL, dataset_version=None)
    trained = await _add_model(db_engine)
    downloaded = await _add_model(db_engine, origin=OriginKind.URL)
    await _use(client, current)

    board = (await client.get("/models/evals")).json()

    assert board["baseline"]["model_id"] == current
    assert board["baseline"]["verdict"] is None
    candidate_ids = [item["model_id"] for item in board["candidates"]]
    assert trained in candidate_ids
    assert downloaded not in candidate_ids and current not in candidate_ids
    candidate = _candidate(board, trained)
    assert (candidate["dataset_version"], candidate["tokens_per_second"]) == ("v0003", 25.0)
    assert (candidate["run"], candidate["verdict"]) == (None, None)
    assert board["criteria"] == {
        "min_gain": 0.02,
        "max_set_drop": 0.01,
        "min_tokens_per_second": 20.0,
    }


async def test_request_queues_evals_for_the_new_model_and_the_model_in_use(
    client: httpx.AsyncClient, db_engine: AsyncEngine
) -> None:
    current = await _add_model(db_engine, origin=OriginKind.URL)
    trained = await _add_model(db_engine)
    await _use(client, current)

    response = await client.post(f"/models/{trained}/evals")

    assert response.status_code == 202
    board = response.json()
    assert board["is_running"] is True
    candidate_run = _candidate(board, trained)["run"]
    baseline_run = board["baseline"]["run"]
    assert (candidate_run["status"], candidate_run["score"]) == ("running", None)
    assert baseline_run["status"] == "running"
    statuses = await _eval_jobs(db_engine, {candidate_run["id"], baseline_run["id"]})
    assert statuses == ["queued", "queued"]

    # 돌리는 중에는 같은 모델의 평가를 또 등록하지 않습니다.
    again = await client.post(f"/models/{trained}/evals")
    assert (again.status_code, again.json()["error"]["code"]) == (409, "eval_in_progress")


async def test_model_in_use_is_evaluated_again_only_when_the_sets_changed(
    client: httpx.AsyncClient, db_engine: AsyncEngine
) -> None:
    current = await _add_model(db_engine, origin=OriginKind.URL)
    first = await _add_model(db_engine)
    second = await _add_model(db_engine)
    await _use(client, current)

    # 지금 모델의 점수가 지금의 세트로 낸 것이면 새 모델만 평가합니다.
    await _finish_eval(db_engine, current, _repository_sets())
    board = (await client.post(f"/models/{first}/evals")).json()
    assert board["baseline"]["run"]["status"] == "done"
    assert _candidate(board, first)["run"]["status"] == "running"

    # 그 뒤에 세트가 바뀌었으면(여기서는 옛 버전의 점수) 지금 모델도 다시 평가합니다.
    stale = _repository_sets()
    stale[0]["set_version"] += 1
    await _finish_eval(db_engine, current, stale)
    board = (await client.post(f"/models/{second}/evals")).json()
    assert board["baseline"]["run"]["status"] == "running"


async def test_request_refuses_models_that_cannot_be_evaluated(
    client: httpx.AsyncClient, db_engine: AsyncEngine
) -> None:
    # 바탕 모델을 정하지 않은 어댑터는 올릴 수 없습니다.
    adapter = await _add_model(db_engine, kind=ModelKind.ADAPTER)

    unsupported = await client.post(f"/models/{adapter}/evals")
    unknown = await client.post(f"/models/{uuid.uuid4()}/evals")

    assert (unsupported.status_code, unsupported.json()["error"]["code"]) == (
        409,
        "eval_unsupported_model",
    )
    assert (unknown.status_code, unknown.json()["error"]["code"]) == (404, "model_not_found")


async def test_an_adapter_with_a_base_model_is_evaluated_and_replaces_the_model_in_use(
    client: httpx.AsyncClient, db_engine: AsyncEngine
) -> None:
    base = await _add_model(db_engine, origin=OriginKind.URL)
    # 주소에서 받은 어댑터도 학습 결과물로 봅니다.
    adapter = await _add_model(
        db_engine, origin=OriginKind.URL, kind=ModelKind.ADAPTER, base_model_id=base
    )
    await _use(client, base)

    # 1) 어댑터가 학습 결과물로 보이고, 평가를 맡길 수 있습니다.
    listed = (await client.get("/models/evals")).json()
    started = await client.post(f"/models/{adapter}/evals")
    assert _candidate(listed, adapter)["base_model"] is None
    assert started.status_code == 202
    assert _candidate(started.json(), adapter)["run"]["status"] == "running"

    # 2) 기준을 채우면 어댑터가 자리에 꽂히고, 바탕 모델로 되돌릴 수 있습니다.
    await _finish_eval(db_engine, base, _sets(70, 72))
    await _finish_eval(db_engine, adapter, _sets(76, 72))
    replaced = await client.post(f"/models/{adapter}/replace")
    assert replaced.status_code == 200
    assert await _chat_model(client) == adapter
    assert replaced.json()["rollback"]["model_id"] == base


async def test_cancel_stops_a_waiting_eval_and_frees_the_model(
    client: httpx.AsyncClient, db_engine: AsyncEngine
) -> None:
    trained = await _add_model(db_engine)
    await _use(client, None)
    started = (await client.post(f"/models/{trained}/evals")).json()
    run_id = _candidate(started, trained)["run"]["id"]

    # 평가하는 중인 모델은 지울 수 없습니다.
    refused = await client.delete(f"/models/{trained}")
    assert (refused.status_code, refused.json()["error"]["code"]) == (409, "model_evaluating")

    response = await client.post(f"/models/{trained}/evals/cancel")

    assert response.status_code == 200
    run = _candidate(response.json(), trained)["run"]
    assert (run["status"], run["error_code"]) == ("failed", "eval_cancelled")
    assert await _eval_jobs(db_engine, {run_id}) == ["cancelled"]
    assert (await client.delete(f"/models/{trained}")).status_code == 204


async def test_verdict_replace_and_rollback(
    client: httpx.AsyncClient, db_engine: AsyncEngine
) -> None:
    current = await _add_model(db_engine, origin=OriginKind.URL)
    trained = await _add_model(db_engine)
    await _use(client, current)
    await _finish_eval(db_engine, current, _sets(70, 72))
    await _finish_eval(db_engine, trained, _sets(76, 71))

    # 1) 판정: 전체가 2.5%p 오르고, 가장 많이 내린 세트(도구 호출)는 1%p만 내렸습니다.
    board = (await client.get("/models/evals")).json()
    candidate = _candidate(board, trained)
    verdict = candidate["verdict"]
    assert candidate["run"]["score"] == 0.735
    assert (verdict["recommended"], verdict["blockers"]) == (True, [])
    assert (verdict["before"], verdict["after"]) == (0.71, 0.735)
    assert round(verdict["gain"], 4) == 0.025
    assert verdict["worst_set"]["set_id"] == "tools"
    assert round(verdict["worst_set"]["delta"], 4) == -0.01

    # 2) 교체: 자리에 새 모델이 꽂히고, 이전 모델로 되돌릴 수 있게 됩니다.
    replaced = await client.post(f"/models/{trained}/replace")
    assert replaced.status_code == 200
    board = replaced.json()
    assert await _chat_model(client) == trained
    assert board["baseline"]["model_id"] == trained
    assert board["rollback"]["available"] is True
    assert board["rollback"]["model_id"] == current

    # 3) 되돌리기: 한 번에 이전 모델로 돌아가고, 새 모델은 지워지지 않고 목록에 남습니다.
    rolled_back = await client.post("/models/evals/rollback")
    assert rolled_back.status_code == 200
    board = rolled_back.json()
    assert await _chat_model(client) == current
    assert board["baseline"]["model_id"] == current
    assert _candidate(board, trained)["verdict"]["recommended"] is True
    assert board["rollback"]["model_id"] == trained


@pytest.mark.parametrize(
    ("candidate_sets", "tokens_per_second", "blockers"),
    [
        (_sets(71, 71), 25.0, ["gain_too_small"]),
        (_sets(90, 60), 25.0, ["set_dropped"]),
        (_sets(90, 90), 12.0, ["too_slow"]),
        (_sets(90, 90, chat_version=2), 25.0, ["sets_differ"]),
    ],
)
async def test_replace_is_refused_when_the_rules_do_not_hold(
    client: httpx.AsyncClient,
    db_engine: AsyncEngine,
    candidate_sets: list[dict[str, Any]],
    tokens_per_second: float,
    blockers: list[str],
) -> None:
    current = await _add_model(db_engine, origin=OriginKind.URL)
    trained = await _add_model(db_engine, tokens_per_second=tokens_per_second)
    await _use(client, current)
    await _finish_eval(db_engine, current, _sets(70, 70))
    await _finish_eval(db_engine, trained, candidate_sets)

    board = (await client.get("/models/evals")).json()
    response = await client.post(f"/models/{trained}/replace")

    verdict = _candidate(board, trained)["verdict"]
    assert (verdict["recommended"], verdict["blockers"]) == (False, blockers)
    assert (response.status_code, response.json()["error"]["code"]) == (
        409,
        "replace_not_recommended",
    )
    assert await _chat_model(client) == current


async def test_replace_is_refused_before_both_evals_finish(
    client: httpx.AsyncClient, db_engine: AsyncEngine
) -> None:
    current = await _add_model(db_engine, origin=OriginKind.URL)
    trained = await _add_model(db_engine)
    await _use(client, current)
    await _finish_eval(db_engine, trained, _sets(90, 90))

    response = await client.post(f"/models/{trained}/replace")
    unknown = await client.post(f"/models/{uuid.uuid4()}/replace")

    assert (response.status_code, response.json()["error"]["code"]) == (
        409,
        "replace_not_recommended",
    )
    assert unknown.status_code == 404
    assert await _chat_model(client) == current


async def test_replace_over_the_gpu_budget_changes_nothing(
    client: httpx.AsyncClient, db_engine: AsyncEngine
) -> None:
    current = await _add_model(db_engine, origin=OriginKind.URL)
    trained = await _add_model(db_engine, measured_mb=40000)
    await _use(client, current)
    await _finish_eval(db_engine, current, _sets(70, 70))
    await _finish_eval(db_engine, trained, _sets(90, 90))

    response = await client.post(f"/models/{trained}/replace")

    assert (response.status_code, response.json()["error"]["code"]) == (409, "gpu_budget_exceeded")
    assert response.json()["error"]["data"]["operating_mode"] == _NORMAL
    assert await _chat_model(client) == current


async def test_rollback_is_refused_when_there_is_no_earlier_model(
    client: httpx.AsyncClient, db_engine: AsyncEngine
) -> None:
    current = await _add_model(db_engine, origin=OriginKind.URL)
    await _use(client, None)
    await _use(client, current)

    board = (await client.get("/models/evals")).json()
    response = await client.post("/models/evals/rollback")

    assert board["rollback"] == {"available": False, "model_id": None, "model_name": None}
    assert (response.status_code, response.json()["error"]["code"]) == (409, "rollback_unavailable")
    assert await _chat_model(client) == current
