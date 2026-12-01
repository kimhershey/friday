"""
@file test_models.py
@description 모델 관리 API(SVC-MODEL) — 등록부, 가져오기, 파일 올리기(IF-10), 자리 배정을 실제 PostgreSQL로 확인합니다.
@module backend.tests.test_models

자리 배정은 다른 테스트(대화)가 쓰는 일반 모드와 겹치지 않게 양보 모드로 확인합니다.
"""

import uuid
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy.ext.asyncio import AsyncEngine

from backend.app.core.app import create_app
from backend.tests.conftest import WEB_TOKEN, build_test_settings
from shared.config.settings import GpuSettings, UploadLinkSettings
from shared.db.engine import create_session_factory, session_scope
from shared.db.repositories.jobs_repository import JobsRepository
from shared.db.repositories.models_repository import ModelsRepository
from shared.db.tables.models import ModelRow
from shared.domain.gpu_budget import MEASURED_GPU_MEMORY_KEY
from shared.domain.jobs import JobKind, JobStatus, ModelImportStep
from shared.domain.models import SLOT_DEFINITIONS, ModelFormat, ModelKind, ModelStatus, OriginKind
from shared.domain.operating_mode import OperatingMode
from shared.protocol.service_token import build_authorization_value
from shared.storage.keys import model_file_key
from shared.storage.local_file_storage import LocalFileStorage

pytestmark = pytest.mark.db

_HEADERS = {"Authorization": build_authorization_value(WEB_TOKEN)}
_WEB_ORIGIN = "http://127.0.0.1:3000"
_MODE = OperatingMode.YIELD.value
_YIELD_BUDGET_MB = 9216
_MAX_UPLOAD_BYTES = 4096


def _unique(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4().hex[:8]}"


@pytest.fixture
def storage(tmp_path: Path) -> LocalFileStorage:
    return LocalFileStorage(tmp_path)


@pytest.fixture
def app(db_engine: AsyncEngine, storage: LocalFileStorage) -> FastAPI:
    settings = build_test_settings(
        gpu=GpuSettings(
            total_memory_mb=32768,
            budget_normal_mb=28672,
            budget_yield_mb=_YIELD_BUDGET_MB,
            _env_file=None,
        ),
        upload_link=UploadLinkSettings(max_bytes=_MAX_UPLOAD_BYTES, _env_file=None),
    )
    return create_app(settings, engine=db_engine, storage=storage)


@pytest.fixture
async def client(app: FastAPI) -> AsyncIterator[httpx.AsyncClient]:
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(
        transport=transport, base_url="http://backend.test", headers=_HEADERS
    ) as http_client:
        yield http_client


@pytest.fixture
async def browser(app: FastAPI) -> AsyncIterator[httpx.AsyncClient]:
    """서비스 토큰이 없는 화면 쪽 클라이언트."""
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(
        transport=transport, base_url="http://backend.test"
    ) as http_client:
        yield http_client


@pytest.fixture
async def empty_slots(client: httpx.AsyncClient) -> None:
    """양보 모드의 자리를 모두 비웁니다."""
    assignments = {definition.name: None for definition in SLOT_DEFINITIONS}
    response = await client.put(f"/models/slots/{_MODE}", json={"assignments": assignments})
    assert response.status_code == 200


async def _add_model(
    db_engine: AsyncEngine,
    *,
    kind: ModelKind = ModelKind.CHAT,
    status: ModelStatus = ModelStatus.AVAILABLE,
    measured_mb: int | None = 4000,
) -> str:
    """등록부에 모델 하나를 바로 넣습니다."""
    measurements: dict[str, Any] = {}
    if measured_mb is not None:
        measurements[MEASURED_GPU_MEMORY_KEY] = measured_mb
    async with session_scope(create_session_factory(db_engine)) as session:
        model = await ModelsRepository(session).add(
            ModelRow(
                name=_unique("model"),
                version="1",
                kind=kind.value,
                model_format=ModelFormat.GGUF.value,
                origin_kind=OriginKind.LOCAL_FILE.value,
                origin_ref="model.gguf",
                size_bytes=1024,
                measurements=measurements,
                status=status.value,
            )
        )
        return str(model.id)


def _import_body(**overrides: Any) -> dict[str, Any]:
    body: dict[str, Any] = {
        "name": _unique("gemma"),
        "version": "q4",
        "kind": "chat",
        "model_format": "gguf",
        "quantization": "Q4_K_M",
        "license_name": "Gemma Terms of Use",
        "license_commercial_use": True,
        "license_shareable": True,
        "url": "https://models.example/gemma.gguf",
    }
    body.update(overrides)
    return body


def _upload_body(size_bytes: int, **overrides: Any) -> dict[str, Any]:
    body = _import_body(file_name="내 모델.gguf", size_bytes=size_bytes, **overrides)
    del body["url"]
    return body


async def _open_upload(client: httpx.AsyncClient, size_bytes: int) -> dict[str, Any]:
    response = await client.post("/models/uploads", json=_upload_body(size_bytes))
    assert response.status_code == 201
    ticket: dict[str, Any] = response.json()
    return ticket


def _error(response: httpx.Response) -> dict[str, Any]:
    error: dict[str, Any] = response.json()["error"]
    return error


# ── 권한 ─────────────────────────────────────────────────


async def test_requests_without_service_token_are_refused(browser: httpx.AsyncClient) -> None:
    for method, path in (
        ("GET", "/models"),
        ("POST", "/models/uploads"),
        ("GET", f"/models/slots/{_MODE}"),
        ("PUT", f"/models/slots/{_MODE}"),
    ):
        response = await browser.request(method, path)

        assert response.status_code == 401, path
        assert _error(response)["code"] == "service_token_invalid"


# ── 가져오기 ───────────────────────────────────────────────


async def test_import_from_url_registers_model_and_queues_job(
    client: httpx.AsyncClient, db_engine: AsyncEngine
) -> None:
    body = _import_body(profile_id="gemma-4")

    response = await client.post("/models/imports", json=body)

    assert response.status_code == 202
    model = response.json()
    assert model["status"] == "importing"
    assert model["origin_kind"] == "url"
    assert model["profile_id"] == "gemma-4"
    assert model["license"] == {
        "name": "Gemma Terms of Use",
        "commercial_use": True,
        "shareable": True,
    }
    assert model["memory_mb"] is None
    assert "storage_key" not in model
    progress = model["import_progress"]
    assert progress["step_number"] == 0
    assert progress["step_count"] == 7

    async with session_scope(create_session_factory(db_engine)) as session:
        job = await JobsRepository(session).get(uuid.UUID(progress["job_id"]))
        assert job is not None
        assert job.kind == JobKind.MODEL_IMPORT.value
        assert job.status == JobStatus.QUEUED.value
        assert job.payload == {"model_id": model["id"], "source": "url"}


async def test_import_refuses_duplicate_name_unknown_profile_and_plain_http(
    client: httpx.AsyncClient,
) -> None:
    body = _import_body()
    assert (await client.post("/models/imports", json=body)).status_code == 202

    duplicate = await client.post("/models/imports", json=body)
    unknown_profile = await client.post("/models/imports", json=_import_body(profile_id="nope"))
    plain_http = await client.post(
        "/models/imports", json=_import_body(url="http://models.example/a.gguf")
    )
    with_account = await client.post(
        "/models/imports", json=_import_body(url="https://user:pw@models.example/a.gguf")
    )

    assert duplicate.status_code == 409
    assert _error(duplicate)["code"] == "model_name_taken"
    assert unknown_profile.status_code == 422
    assert _error(unknown_profile)["code"] == "profile_not_found"
    assert plain_http.status_code == 422
    assert with_account.status_code == 422
    # 받은 값을 되돌려주지 않습니다.
    assert "pw" not in with_account.text


async def test_list_shows_import_step_as_number(
    client: httpx.AsyncClient, db_engine: AsyncEngine
) -> None:
    model = (await client.post("/models/imports", json=_import_body())).json()
    job_id = uuid.UUID(model["import_progress"]["job_id"])
    async with session_scope(create_session_factory(db_engine)) as session:
        await JobsRepository(session).set_step(
            job_id, ModelImportStep.TRIAL_LOAD.value, progress=0.6
        )
        await ModelsRepository(session).set_status(uuid.UUID(model["id"]), ModelStatus.VERIFYING)

    response = await client.get("/models")

    assert response.status_code == 200
    listed = next(item for item in response.json()["items"] if item["id"] == model["id"])
    assert listed["status"] == "verifying"
    assert listed["import_progress"]["step"] == "trial_load"
    assert listed["import_progress"]["step_number"] == 5
    assert listed["import_progress"]["progress"] == 0.6


async def test_cancel_import_cancels_job_and_marks_model_failed(
    client: httpx.AsyncClient, db_engine: AsyncEngine
) -> None:
    model = (await client.post("/models/imports", json=_import_body())).json()
    job_id = uuid.UUID(model["import_progress"]["job_id"])

    blocked_delete = await client.delete(f"/models/{model['id']}")
    cancelled = await client.post(f"/models/{model['id']}/import/cancel")
    again = await client.post(f"/models/{model['id']}/import/cancel")
    deleted = await client.delete(f"/models/{model['id']}")

    assert blocked_delete.status_code == 409
    assert _error(blocked_delete)["code"] == "model_importing"
    assert cancelled.status_code == 200
    assert cancelled.json()["status"] == "failed"
    assert cancelled.json()["status_detail"] == "import_cancelled"
    assert cancelled.json()["import_progress"] is None
    assert again.status_code == 409
    assert _error(again)["code"] == "model_not_importing"
    assert deleted.status_code == 204
    assert (await client.get(f"/models/{model['id']}")).status_code == 404

    async with session_scope(create_session_factory(db_engine)) as session:
        job = await JobsRepository(session).get(job_id)
        assert job is not None
        assert job.status == JobStatus.CANCELLED.value


# ── 프로필 ───────────────────────────────────────────────


async def test_profiles_are_listed_and_linked(
    client: httpx.AsyncClient, db_engine: AsyncEngine
) -> None:
    model_id = await _add_model(db_engine)

    profiles = await client.get("/models/profiles")
    linked = await client.put(f"/models/{model_id}/profile", json={"profile_id": "qwen-3.8"})
    unknown = await client.put(f"/models/{model_id}/profile", json={"profile_id": "nope"})
    missing = await client.put(f"/models/{uuid.uuid4()}/profile", json={"profile_id": "qwen-3.8"})

    assert {"default", "gemma-4", "qwen-3.8"} <= set(profiles.json()["items"])
    assert linked.status_code == 200
    assert linked.json()["profile_id"] == "qwen-3.8"
    assert unknown.status_code == 422
    assert _error(unknown)["code"] == "profile_not_found"
    assert missing.status_code == 404


# ── 파일 올리기 (IF-10) ─────────────────────────────────────────


async def test_upload_with_ticket_stores_file_and_queues_job(
    client: httpx.AsyncClient,
    browser: httpx.AsyncClient,
    storage: LocalFileStorage,
    db_engine: AsyncEngine,
) -> None:
    content = b"GGUF" + b"\x00" * 252
    ticket = await _open_upload(client, len(content))
    model_id = ticket["model"]["id"]
    assert ticket["upload_path"] == f"/uploads/models/{model_id}"
    assert ticket["model"]["status"] == "importing"
    assert ticket["model"]["origin_ref"] == "내 모델.gguf"
    assert ticket["model"]["import_progress"] is None

    response = await browser.put(
        ticket["upload_path"],
        content=content,
        headers={"Authorization": f"Bearer {ticket['token']}", "Origin": _WEB_ORIGIN},
    )

    assert response.status_code == 201
    assert response.headers["access-control-allow-origin"] == _WEB_ORIGIN
    result = response.json()
    assert result["size_bytes"] == len(content)
    assert await storage.read_bytes(model_file_key(model_id, "gguf")) == content

    model = (await client.get(f"/models/{model_id}")).json()
    assert model["size_bytes"] == len(content)
    assert model["memory_is_estimated"] is True
    assert model["import_progress"]["job_id"] == result["job_id"]
    async with session_scope(create_session_factory(db_engine)) as session:
        job = await JobsRepository(session).get(uuid.UUID(result["job_id"]))
        assert job is not None
        assert job.payload == {"model_id": model_id, "source": "local_file"}

    # 표는 한 번만 쓸 수 있습니다.
    reused = await browser.put(
        ticket["upload_path"],
        content=content,
        headers={"Authorization": f"Bearer {ticket['token']}"},
    )
    assert reused.status_code == 401
    assert _error(reused)["code"] == "upload_ticket_invalid"


async def test_upload_is_refused_without_a_matching_ticket(
    client: httpx.AsyncClient, browser: httpx.AsyncClient, storage: LocalFileStorage
) -> None:
    content = b"x" * 64
    ticket = await _open_upload(client, len(content))
    other = await _open_upload(client, len(content))

    no_token = await browser.put(ticket["upload_path"], content=content)
    service_token = await browser.put(ticket["upload_path"], content=content, headers=_HEADERS)
    wrong_model = await browser.put(
        ticket["upload_path"],
        content=content,
        headers={"Authorization": f"Bearer {other['token']}"},
    )

    for response in (no_token, service_token, wrong_model):
        assert response.status_code == 401
        assert _error(response)["code"] == "upload_ticket_invalid"
    assert await storage.stat(model_file_key(ticket["model"]["id"], "gguf")) is None


async def test_expired_ticket_is_refused(app: FastAPI, client: httpx.AsyncClient) -> None:
    ticket = await _open_upload(client, 16)
    service = app.state.model_upload_service
    # 표가 끝난 뒤의 시각으로 시계를 돌립니다.
    original_now = service._now
    service._now = lambda: original_now().replace(year=original_now().year + 1)

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://backend.test") as browser:
        response = await browser.put(
            ticket["upload_path"],
            content=b"x" * 16,
            headers={"Authorization": f"Bearer {ticket['token']}"},
        )

    assert response.status_code == 401
    assert _error(response)["code"] == "upload_ticket_invalid"


async def test_upload_with_wrong_size_is_dropped_and_model_fails(
    client: httpx.AsyncClient, browser: httpx.AsyncClient, storage: LocalFileStorage
) -> None:
    async def _chunks(total: int) -> AsyncIterator[bytes]:
        for _ in range(total // 16):
            yield b"y" * 16

    short = await _open_upload(client, 64)
    long = await _open_upload(client, 64)
    declared = await _open_upload(client, 64)

    # 크기를 밝히지 않고 보내는 경우(조각 전송)와 밝힌 크기가 다른 경우를 모두 막습니다.
    short_response = await browser.put(
        short["upload_path"],
        content=_chunks(32),
        headers={"Authorization": f"Bearer {short['token']}"},
    )
    long_response = await browser.put(
        long["upload_path"],
        content=_chunks(128),
        headers={"Authorization": f"Bearer {long['token']}"},
    )
    declared_response = await browser.put(
        declared["upload_path"],
        content=b"y" * 48,
        headers={"Authorization": f"Bearer {declared['token']}"},
    )

    for ticket, response in (
        (short, short_response),
        (long, long_response),
        (declared, declared_response),
    ):
        model_id = ticket["model"]["id"]
        assert response.status_code == 400
        assert _error(response)["code"] == "upload_size_mismatch"
        assert _error(response)["data"]["expected_bytes"] == 64
        assert await storage.stat(model_file_key(model_id, "gguf")) is None
        model = (await client.get(f"/models/{model_id}")).json()
        assert model["status"] == "failed"
        assert model["status_detail"] == "upload_size_mismatch"
        assert model["import_progress"] is None


async def test_upload_larger_than_limit_is_refused_before_registering(
    client: httpx.AsyncClient,
) -> None:
    body = _upload_body(_MAX_UPLOAD_BYTES + 1)

    response = await client.post("/models/uploads", json=body)

    assert response.status_code == 413
    assert _error(response)["code"] == "upload_too_large"
    assert _error(response)["data"] == {"max_bytes": _MAX_UPLOAD_BYTES}
    names = [item["name"] for item in (await client.get("/models")).json()["items"]]
    assert body["name"] not in names


async def test_browser_origin_is_limited_to_web_server_and_upload_method(
    browser: httpx.AsyncClient,
) -> None:
    path = f"/uploads/models/{uuid.uuid4()}"
    preflight = {
        "Access-Control-Request-Method": "PUT",
        "Access-Control-Request-Headers": "authorization",
    }

    allowed = await browser.options(path, headers={"Origin": _WEB_ORIGIN, **preflight})
    other_origin = await browser.options(
        path, headers={"Origin": "http://evil.example", **preflight}
    )
    other_method = await browser.options(
        "/models",
        headers={"Origin": _WEB_ORIGIN, "Access-Control-Request-Method": "DELETE"},
    )

    assert allowed.status_code == 200
    assert allowed.headers["access-control-allow-origin"] == _WEB_ORIGIN
    assert other_origin.status_code == 400
    assert "access-control-allow-origin" not in other_origin.headers
    assert other_method.status_code == 400


async def test_delete_removes_uploaded_file(
    client: httpx.AsyncClient, browser: httpx.AsyncClient, storage: LocalFileStorage
) -> None:
    content = b"z" * 32
    ticket = await _open_upload(client, len(content))
    model_id = ticket["model"]["id"]
    await browser.put(
        ticket["upload_path"],
        content=content,
        headers={"Authorization": f"Bearer {ticket['token']}"},
    )
    await client.post(f"/models/{model_id}/import/cancel")

    response = await client.delete(f"/models/{model_id}")

    assert response.status_code == 204
    assert await storage.stat(model_file_key(model_id, "gguf")) is None


# ── 보관 ─────────────────────────────────────────────────


async def test_archive_and_restore(client: httpx.AsyncClient, db_engine: AsyncEngine) -> None:
    model_id = await _add_model(db_engine)

    archived = await client.post(f"/models/{model_id}/archive")
    archived_again = await client.post(f"/models/{model_id}/archive")
    restored = await client.post(f"/models/{model_id}/restore")

    assert archived.json()["status"] == "archived"
    assert archived_again.status_code == 409
    assert _error(archived_again)["code"] == "model_status_conflict"
    assert restored.json()["status"] == "available"


# ── 자리 배정 ───────────────────────────────────────────────


@pytest.mark.usefixtures("empty_slots")
async def test_board_lists_every_slot_with_budget(client: httpx.AsyncClient) -> None:
    response = await client.get(f"/models/slots/{_MODE}")

    assert response.status_code == 200
    board = response.json()
    assert board["operating_mode"] == _MODE
    assert board["saved"] is True
    assert board["total_mb"] == 32768
    assert board["budget_mb"] == _YIELD_BUDGET_MB
    assert board["used_mb"] == 0
    assert board["remaining_mb"] == _YIELD_BUDGET_MB
    assert [slot["name"] for slot in board["slots"]] == [
        "chat_main",
        "chat_fast",
        "vision",
        "stt",
        "tts",
        "wake_word",
        "embed",
    ]
    by_name = {slot["name"]: slot for slot in board["slots"]}
    assert by_name["chat_fast"]["shares_with"] == "chat_main"
    assert by_name["wake_word"]["uses_gpu"] is False


@pytest.mark.usefixtures("empty_slots")
async def test_saving_slots_within_budget_records_deployments(
    client: httpx.AsyncClient, db_engine: AsyncEngine
) -> None:
    first = await _add_model(db_engine, measured_mb=5000)
    second = await _add_model(db_engine, measured_mb=6000)
    stt = await _add_model(db_engine, kind=ModelKind.STT, measured_mb=1600)

    saved = await client.put(
        f"/models/slots/{_MODE}", json={"assignments": {"chat_main": first, "stt": stt}}
    )
    swapped = await client.put(
        f"/models/slots/{_MODE}", json={"assignments": {"chat_main": second}}
    )

    assert saved.status_code == 200
    board = saved.json()
    by_name = {slot["name"]: slot for slot in board["slots"]}
    assert board["used_mb"] == 6600
    assert board["remaining_mb"] == _YIELD_BUDGET_MB - 6600
    assert by_name["chat_main"]["model_id"] == first
    assert by_name["chat_main"]["memory_mb"] == 5000
    # 비워 둔 자리는 주 대화 모델을 함께 쓰고 메모리를 더 쓰지 않습니다.
    assert by_name["chat_fast"]["model_id"] is None
    assert by_name["chat_fast"]["effective_model_id"] == first
    assert by_name["chat_fast"]["shared_from"] == "chat_main"
    assert by_name["chat_fast"]["memory_mb"] == 0

    # 적지 않은 자리는 그대로 남습니다.
    swapped_board = swapped.json()
    swapped_slots = {slot["name"]: slot for slot in swapped_board["slots"]}
    assert swapped_board["used_mb"] == 7600
    assert swapped_slots["stt"]["model_id"] == stt
    assert (await client.get(f"/models/slots/{_MODE}")).json() == swapped_board

    deployments = (await client.get("/models/deployments", params={"limit": 3})).json()["items"]
    latest = deployments[0]
    assert latest["slot"] == "chat_main"
    assert latest["model_id"] == second
    assert latest["previous_model_id"] == first
    assert latest["budget"] == {"total_mb": 32768, "budget_mb": _YIELD_BUDGET_MB, "used_mb": 7600}

    # 꽂혀 있는 모델은 지우거나 보관할 수 없습니다.
    in_use = (await client.get(f"/models/{second}")).json()["in_use"]
    assert {"operating_mode": _MODE, "slot": "chat_main"} in in_use
    for response in (
        await client.delete(f"/models/{second}"),
        await client.post(f"/models/{second}/archive"),
    ):
        assert response.status_code == 409
        assert _error(response)["code"] == "model_in_use"


@pytest.mark.usefixtures("empty_slots")
async def test_over_budget_combination_is_not_saved_and_reports_excess(
    client: httpx.AsyncClient, db_engine: AsyncEngine
) -> None:
    small = await _add_model(db_engine, measured_mb=5000)
    large = await _add_model(db_engine, measured_mb=8000)
    await client.put(f"/models/slots/{_MODE}", json={"assignments": {"chat_main": small}})
    before = (await client.get(f"/models/slots/{_MODE}")).json()
    body = {"assignments": {"chat_fast": large}}

    checked = await client.post(f"/models/slots/{_MODE}/check", json=body)
    refused = await client.put(f"/models/slots/{_MODE}", json=body)

    over_mb = 13000 - _YIELD_BUDGET_MB
    assert checked.status_code == 200
    assert checked.json()["saved"] is False
    assert checked.json()["within_budget"] is False
    assert checked.json()["over_mb"] == over_mb
    assert refused.status_code == 409
    assert _error(refused)["code"] == "gpu_budget_exceeded"
    assert _error(refused)["data"] == {
        "over_mb": over_mb,
        "used_mb": 13000,
        "budget_mb": _YIELD_BUDGET_MB,
    }
    assert (await client.get(f"/models/slots/{_MODE}")).json() == before


@pytest.mark.usefixtures("empty_slots")
async def test_minimal_mode_has_no_gpu_budget(
    client: httpx.AsyncClient, db_engine: AsyncEngine
) -> None:
    chat = await _add_model(db_engine, measured_mb=100)
    embed = await _add_model(db_engine, kind=ModelKind.EMBEDDING, measured_mb=900)
    mode = OperatingMode.MINIMAL.value

    gpu_slot = await client.put(f"/models/slots/{mode}", json={"assignments": {"chat_main": chat}})
    cpu_slot = await client.put(f"/models/slots/{mode}", json={"assignments": {"embed": embed}})
    await client.put(f"/models/slots/{mode}", json={"assignments": {"embed": None}})

    assert gpu_slot.status_code == 409
    assert _error(gpu_slot)["data"]["over_mb"] == 100
    assert cpu_slot.status_code == 200
    assert cpu_slot.json()["used_mb"] == 0


@pytest.mark.usefixtures("empty_slots")
async def test_slot_refuses_wrong_kind_unavailable_model_and_unknown_names(
    client: httpx.AsyncClient, db_engine: AsyncEngine
) -> None:
    stt = await _add_model(db_engine, kind=ModelKind.STT)
    importing = await _add_model(db_engine, status=ModelStatus.VERIFYING)

    async def _save(assignments: dict[str, str | None]) -> httpx.Response:
        return await client.put(f"/models/slots/{_MODE}", json={"assignments": assignments})

    wrong_kind = await _save({"chat_main": stt})
    unavailable = await _save({"chat_main": importing})
    unknown_slot = await _save({"chat_big": stt})
    unknown_model = await _save({"chat_main": str(uuid.uuid4())})
    unknown_mode = await client.get("/models/slots/turbo")

    assert (wrong_kind.status_code, _error(wrong_kind)["code"]) == (409, "model_kind_mismatch")
    assert (unavailable.status_code, _error(unavailable)["code"]) == (409, "model_not_available")
    assert _error(unavailable)["data"] == {"slot": "chat_main", "status": "verifying"}
    assert (unknown_slot.status_code, _error(unknown_slot)["code"]) == (422, "slot_unknown")
    assert (unknown_model.status_code, _error(unknown_model)["code"]) == (404, "model_not_found")
    assert unknown_mode.status_code == 422
