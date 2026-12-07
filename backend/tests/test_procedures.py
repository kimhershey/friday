"""
@file test_procedures.py
@description 저장한 절차(AG-07) — 저장, 이름으로 꺼내기, 실행 기록, 지우기와 그 도구, 목록 API를 실제 PostgreSQL에서 확인합니다.
@module backend.tests.test_procedures
"""

import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncEngine

from backend.app.core.app import create_app
from backend.app.core.errors import ApiError
from backend.app.services.procedure_service import ProcedureService
from backend.app.tools.base import ToolContext, ToolError
from backend.app.tools.procedure_tools import (
    DeleteProcedureTool,
    GetProceduresTool,
    RunProcedureTool,
    SaveProcedureTool,
    describe_saved_names,
)
from backend.tests.conftest import WEB_TOKEN, build_test_settings
from shared.db.engine import SessionFactory, create_session_factory, session_scope
from shared.db.tables.jobs import ProcedureRow
from shared.domain.tools import PermissionGrade, RequestChannel, ToolGroup
from shared.protocol.service_token import build_authorization_value

pytestmark = pytest.mark.db

_HEADERS = {"Authorization": build_authorization_value(WEB_TOKEN)}
_NOW = datetime(2026, 12, 6, 18, 0, tzinfo=UTC)
_CONTEXT = ToolContext(turn_id="t1", conversation_id=None, channel=RequestChannel.VOICE, now=_NOW)
_LEAVING = ["크롬을 닫는다", "음악을 멈춘다", "PC를 잠근다"]


@pytest.fixture
def factory(db_engine: AsyncEngine) -> SessionFactory:
    return create_session_factory(db_engine)


@pytest.fixture(autouse=True)
async def clean_procedures(factory: SessionFactory) -> AsyncIterator[None]:
    """다른 시험이 남긴 절차 없이 시작하고, 만든 절차를 남기지 않습니다."""
    async with session_scope(factory) as session:
        await session.execute(delete(ProcedureRow))
    yield
    async with session_scope(factory) as session:
        await session.execute(delete(ProcedureRow))


@pytest.fixture
def service(factory: SessionFactory) -> ProcedureService:
    return ProcedureService(session_factory=factory, clock=lambda: _NOW)


@pytest.fixture
def app(db_engine: AsyncEngine) -> FastAPI:
    return create_app(build_test_settings(), engine=db_engine)


@pytest.fixture
async def client(app: FastAPI) -> AsyncIterator[httpx.AsyncClient]:
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(
        transport=transport, base_url="http://backend.test", headers=_HEADERS
    ) as http_client:
        yield http_client


async def _refused(work: Any) -> ApiError:
    """서비스가 거절하는지 보고 그 오류를 돌려줍니다."""
    with pytest.raises(ApiError) as caught:
        await work
    return caught.value


# ── 서비스 ────────────────────────────────────────────────────


async def test_a_procedure_is_saved_with_tidied_name_and_steps(service: ProcedureService) -> None:
    saved = await service.save("  퇴근   모드 ", [" 크롬을\n닫는다 ", "", "PC를 잠근다"])

    listed = await service.list_procedures()

    assert (saved.name, saved.steps) == ("퇴근 모드", ["크롬을 닫는다", "PC를 잠근다"])
    assert (saved.run_count, saved.last_run_at) == (0, None)
    assert [item.id for item in listed.items] == [saved.id]
    assert listed.limit == 50
    assert service.names == ("퇴근 모드",)


async def test_the_same_name_is_not_saved_twice_unless_told_to_replace(
    service: ProcedureService,
) -> None:
    first = await service.save("퇴근 모드", _LEAVING)

    duplicate = await _refused(service.save("퇴근모드", ["다른 단계"]))
    replaced = await service.save("퇴근모드", ["음악을 멈춘다"], replace=True)

    assert (duplicate.status_code, duplicate.code) == (409, "procedure_duplicate")
    # 같은 절차의 단계와 이름 표기만 바뀝니다.
    assert replaced.id == first.id
    assert (replaced.name, replaced.steps) == ("퇴근모드", ["음악을 멈춘다"])
    assert service.names == ("퇴근모드",)


async def test_names_and_steps_outside_the_limits_are_refused(service: ProcedureService) -> None:
    no_name = await _refused(service.save("   ", _LEAVING))
    long_name = await _refused(service.save("가" * 41, _LEAVING))
    no_steps = await _refused(service.save("퇴근 모드", ["  ", ""]))
    many_steps = await _refused(service.save("퇴근 모드", ["한 단계"] * 13))
    long_step = await _refused(service.save("퇴근 모드", ["짧은 단계", "나" * 201]))

    assert {error.code for error in (no_name, long_name, no_steps, many_steps, long_step)} == {
        "procedure_invalid"
    }
    assert "2번째 단계" in long_step.detail
    assert (await service.list_procedures()).items == []


async def test_only_so_many_procedures_are_kept(factory: SessionFactory) -> None:
    small = ProcedureService(session_factory=factory, max_count=2)
    await small.save("하나", ["한 단계"])
    await small.save("둘", ["한 단계"])

    full = await _refused(small.save("셋", ["한 단계"]))
    # 있던 절차의 단계를 바꾸는 것은 수를 늘리지 않으므로 받습니다.
    await small.save("둘", ["새 단계"], replace=True)

    assert (full.status_code, full.code) == (409, "procedure_limit")


async def test_a_procedure_is_found_by_what_the_user_called_it(service: ProcedureService) -> None:
    await service.save("퇴근 모드", _LEAVING)
    await service.save("퇴근길 음악", ["음악을 튼다"])

    found = await service.find("퇴근모드 실행해 줘")
    unknown = await _refused(service.find("주말 정리"))
    vague = await _refused(service.find("퇴근"))

    assert found.name == "퇴근 모드"
    assert (unknown.status_code, unknown.code) == (404, "procedure_not_found")
    assert (vague.status_code, vague.code) == (409, "procedure_ambiguous")
    assert "퇴근 모드, 퇴근길 음악" in vague.detail


async def test_starting_a_run_is_written_down(service: ProcedureService) -> None:
    await service.save("퇴근 모드", _LEAVING)

    await service.start_run("퇴근 모드")
    started = await service.start_run("퇴근 모드")
    looked = await service.find("퇴근 모드")

    assert (started.run_count, started.last_run_at) == (2, _NOW)
    # 보기만 하면 실행한 것으로 적지 않습니다.
    assert looked.run_count == 2


async def test_a_procedure_is_deleted_by_id_or_by_name(service: ProcedureService) -> None:
    first = await service.save("퇴근 모드", _LEAVING)
    await service.save("아침 뉴스 요약", ["뉴스를 찾아 요약한다"])

    await service.delete(first.id)
    deleted = await service.delete_by_name("아침 뉴스")
    missing = await _refused(service.delete(first.id))

    assert deleted.name == "아침 뉴스 요약"
    assert missing.code == "procedure_not_found"
    assert service.names == ()


async def test_saved_names_are_remembered_when_the_backend_starts(
    service: ProcedureService, factory: SessionFactory
) -> None:
    await service.save("퇴근 모드", _LEAVING)
    restarted = ProcedureService(session_factory=factory)

    before = restarted.names
    loaded = await restarted.load()

    assert (before, loaded) == ((), True)
    assert restarted.names == ("퇴근 모드",)


# ── 도구 ──────────────────────────────────────────────────────


def test_the_tools_carry_their_grades(service: ProcedureService) -> None:
    run = RunProcedureTool(procedures=service).spec
    look = GetProceduresTool(procedures=service).spec
    save = SaveProcedureTool(procedures=service)
    remove = DeleteProcedureTool(procedures=service).spec

    assert [spec.name for spec in (run, look, save.spec, remove)] == [
        "run_procedure",
        "get_procedures",
        "save_procedure",
        "delete_procedure",
    ]
    assert {spec.group for spec in (run, look, save.spec, remove)} == {ToolGroup.PROCEDURES}
    assert (run.base_grade, look.base_grade) == (PermissionGrade.READ, PermissionGrade.READ)
    assert (save.spec.base_grade, remove.base_grade) == (
        PermissionGrade.LIGHT,
        PermissionGrade.LIGHT,
    )
    # 예약으로 돌릴 때는 꺼내 보는 것만 되고, 저장하거나 지우지는 못합니다.
    assert (run.unattended_allowed, look.unattended_allowed) == (True, True)
    assert not save.spec.unattended_allowed
    assert not remove.unattended_allowed
    # 있던 절차의 단계를 바꾸는 일은 승인을 받습니다.
    raised = save.raise_grade({"name": "퇴근 모드", "steps": _LEAVING, "replace": True})
    assert raised is not None
    assert raised.grade is PermissionGrade.REVERSIBLE
    assert save.raise_grade({"name": "퇴근 모드", "steps": _LEAVING}) is None


async def test_saving_by_tool_shows_the_steps_before_it_is_done(
    service: ProcedureService,
) -> None:
    tool = SaveProcedureTool(procedures=service)
    arguments = {"name": "퇴근 모드", "steps": _LEAVING}

    summary = await tool.summarize(arguments)
    output = await tool.run(arguments, _CONTEXT)

    assert (summary.title, summary.target) == ("절차 저장", "퇴근 모드")
    assert summary.detail == "1) 크롬을 닫는다\n2) 음악을 멈춘다\n3) PC를 잠근다"
    assert output.text == (
        "'퇴근 모드' 절차를 3단계로 저장했습니다. 다음부터 이름을 말하면 실행합니다."
    )
    assert output.summary == "퇴근 모드 (3단계)"


async def test_saving_over_a_name_tells_the_model_to_ask_first(
    service: ProcedureService,
) -> None:
    tool = SaveProcedureTool(procedures=service)
    await tool.run({"name": "퇴근 모드", "steps": _LEAVING}, _CONTEXT)

    with pytest.raises(ToolError, match="replace를 true로"):
        await tool.run({"name": "퇴근모드", "steps": ["다른 단계"]}, _CONTEXT)
    replaced = await tool.run(
        {"name": "퇴근 모드", "steps": ["PC를 잠근다"], "replace": True}, _CONTEXT
    )

    assert replaced.summary == "퇴근 모드 (1단계)"


async def test_bad_save_arguments_are_refused(service: ProcedureService) -> None:
    tool = SaveProcedureTool(procedures=service)

    with pytest.raises(ToolError, match="이름"):
        await tool.run({"name": "  ", "steps": _LEAVING}, _CONTEXT)
    with pytest.raises(ToolError, match="단계"):
        await tool.run({"name": "퇴근 모드", "steps": ["  "]}, _CONTEXT)
    with pytest.raises(ToolError, match="12개까지"):
        await tool.run({"name": "퇴근 모드", "steps": ["한 단계"] * 13}, _CONTEXT)


async def test_running_hands_the_steps_to_the_model(service: ProcedureService) -> None:
    await service.save("퇴근 모드", _LEAVING)
    tool = RunProcedureTool(procedures=service)

    output = await tool.run({"name": "퇴근 모드 실행"}, _CONTEXT)

    assert output.text == (
        "[저장된 절차: 퇴근 모드] 사용자가 저장해 둔 절차입니다. 아래 3단계를 적힌 차례대로 지금 수행합니다.\n"
        "1) 크롬을 닫는다\n2) 음악을 멈춘다\n3) PC를 잠근다\n"
        "단계마다 평소에 쓰는 도구로 수행하고, 승인이 필요한 동작은 평소처럼 승인을 받습니다. "
        "한 단계가 안 되면 거기서 멈추고 어디까지 했는지 알립니다. 다 끝나면 한 일을 짧게 알립니다."
    )
    assert output.summary == "퇴근 모드 (3단계)"
    assert (await service.find("퇴근 모드")).run_count == 1


async def test_running_an_unknown_or_vague_name_says_why(service: ProcedureService) -> None:
    await service.save("퇴근 모드", _LEAVING)
    await service.save("퇴근길 음악", ["음악을 튼다"])
    tool = RunProcedureTool(procedures=service)

    with pytest.raises(ToolError, match="그런 이름의 저장된 절차가 없습니다"):
        await tool.run({"name": "주말 정리"}, _CONTEXT)
    with pytest.raises(ToolError, match="퇴근 모드, 퇴근길 음악"):
        await tool.run({"name": "퇴근"}, _CONTEXT)
    with pytest.raises(ToolError, match="이름"):
        await tool.run({"name": " "}, _CONTEXT)


async def test_the_run_tool_tells_the_model_the_saved_names(service: ProcedureService) -> None:
    tool = RunProcedureTool(procedures=service)
    before = tool.spec.description

    await service.save("퇴근 모드", _LEAVING)
    await service.save("아침 뉴스 요약", ["뉴스를 찾아 요약한다"])
    after = tool.spec.description
    await service.delete_by_name("퇴근 모드")

    assert before.endswith("지금 저장된 절차는 없습니다.")
    assert after.endswith("지금 저장된 절차: 아침 뉴스 요약, 퇴근 모드.")
    assert tool.spec.description.endswith("지금 저장된 절차: 아침 뉴스 요약.")
    # 이름이 그대로면 같은 등록 항목을 다시 내줍니다.
    assert tool.spec is tool.spec


def test_only_so_many_names_go_into_the_description() -> None:
    names = tuple(f"절차 {number}" for number in range(1, 24))

    text = describe_saved_names(names)

    assert text.endswith("절차 20 외 3개.")
    assert "절차 21" not in text


async def test_looking_lists_the_procedures_or_shows_one(service: ProcedureService) -> None:
    tool = GetProceduresTool(procedures=service)
    empty = await tool.run({}, _CONTEXT)
    await service.save("퇴근 모드", _LEAVING)
    await service.save("아침 뉴스 요약", ["뉴스를 찾아 요약한다"])

    listed = await tool.run({"name": ""}, _CONTEXT)
    shown = await tool.run({"name": "퇴근 모드"}, _CONTEXT)

    assert empty.text == "저장된 절차가 없습니다."
    assert listed.text == "저장된 절차 2개:\n- 아침 뉴스 요약 (1단계)\n- 퇴근 모드 (3단계)"
    assert shown.text.startswith(
        "[저장된 절차: 퇴근 모드] 3단계. 보여 주기만 하고 수행하지 않습니다.\n1) 크롬을 닫는다"
    )
    # 보기만 해서는 실행한 것으로 적지 않습니다.
    assert (await service.find("퇴근 모드")).run_count == 0
    with pytest.raises(ToolError, match="그런 이름의 저장된 절차가 없습니다"):
        await tool.run({"name": "주말 정리"}, _CONTEXT)


async def test_deleting_by_tool_names_what_goes_away(service: ProcedureService) -> None:
    await service.save("퇴근 모드", _LEAVING)
    tool = DeleteProcedureTool(procedures=service)

    summary = await tool.summarize({"name": "퇴근모드"})
    output = await tool.run({"name": "퇴근모드"}, _CONTEXT)

    assert (summary.target, summary.impact) == (
        "퇴근 모드",
        "저장해 둔 3단계가 지워집니다. 다시 쓰려면 새로 저장해야 합니다.",
    )
    assert output.text == "'퇴근 모드' 절차를 지웠습니다."
    with pytest.raises(ToolError, match="그런 이름의 저장된 절차가 없습니다"):
        await tool.summarize({"name": "퇴근 모드"})


# ── API ───────────────────────────────────────────────────────


async def test_the_api_lists_and_deletes_procedures(
    client: httpx.AsyncClient, app: FastAPI
) -> None:
    service: ProcedureService = app.state.procedure_service
    saved = await service.save("퇴근 모드", _LEAVING)
    await service.start_run("퇴근 모드")

    listed = await client.get("/procedures")
    deleted = await client.delete(f"/procedures/{saved.id}")
    again = await client.delete(f"/procedures/{saved.id}")
    after = await client.get("/procedures")

    assert listed.status_code == 200
    item = listed.json()["items"][0]
    assert (item["id"], item["name"], item["steps"]) == (str(saved.id), "퇴근 모드", _LEAVING)
    assert item["run_count"] == 1
    assert item["last_run_at"] is not None
    assert listed.json()["limit"] == 50
    assert deleted.status_code == 204
    assert (again.status_code, again.json()["error"]["code"]) == (404, "procedure_not_found")
    assert after.json()["items"] == []


async def test_the_api_needs_the_web_token_and_a_real_id(app: FastAPI) -> None:
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://backend.test") as bare:
        unauthorized = await bare.get("/procedures")
        bad_id = await bare.delete("/procedures/not-a-number", headers=_HEADERS)
        unknown = await bare.delete(f"/procedures/{uuid.uuid4()}", headers=_HEADERS)

    assert unauthorized.status_code == 401
    assert bad_id.status_code == 422
    assert unknown.status_code == 404


def test_the_procedure_tools_are_registered_with_the_builtin_tools() -> None:
    registry = create_app(build_test_settings()).state.tool_registry

    names = [tool.spec.name for tool in registry.all()]

    assert {"run_procedure", "get_procedures", "save_procedure", "delete_procedure"} <= set(names)
