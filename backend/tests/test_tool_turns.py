"""
@file test_tool_turns.py
@description 도구를 쓰는 턴을 대화 API부터 내장 도구, 승인 API, 활동 기록 API까지 이어서 확인합니다.
@module backend.tests.test_tool_turns

실제 PostgreSQL과 대본대로 답하는 엔진을 씁니다. 모델이 도구를 부르면 게이트웨이를 거쳐
내장 도구가 돌고, 3등급 동작은 화면의 승인을 받은 뒤에만 수행되는지 봅니다.
"""

import asyncio
import json
import uuid
from collections.abc import AsyncIterator
from contextlib import aclosing
from datetime import UTC, datetime
from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy.ext.asyncio import AsyncEngine

from backend.app.core.app import create_app
from backend.app.schemas.conversations import TurnRequestBody
from backend.app.services.conversation_service import ConversationService
from backend.app.tools.base import ToolContext, ToolError
from backend.app.tools.clock_tools import CurrentTimeTool
from backend.tests.chat_fakes import ScriptedEngines, assign_model
from backend.tests.conftest import WEB_TOKEN, build_test_settings
from backend.tests.tool_fakes import tool_call_script
from harness.engines.scripted import text_script
from harness.messages import Role
from shared.domain.tools import RequestChannel
from shared.protocol.service_token import build_authorization_value

pytestmark = pytest.mark.db

_HEADERS = {"Authorization": build_authorization_value(WEB_TOKEN)}
_WAIT_SECONDS = 5.0


def _parse_events(body: str) -> list[dict[str, Any]]:
    """사건 스트림의 글을 사건 목록으로 바꿉니다."""
    events: list[dict[str, Any]] = []
    for block in body.strip().split("\n\n"):
        lines = dict(line.split(": ", 1) for line in block.splitlines())
        events.append(json.loads(lines["data"]))
    return events


@pytest.fixture
def engines() -> ScriptedEngines:
    return ScriptedEngines()


@pytest.fixture
def app(db_engine: AsyncEngine, engines: ScriptedEngines) -> FastAPI:
    return create_app(build_test_settings(), engine=db_engine, chat_engines=engines)


@pytest.fixture
async def client(app: FastAPI) -> AsyncIterator[httpx.AsyncClient]:
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(
        transport=transport, base_url="http://backend.test", headers=_HEADERS
    ) as http_client:
        yield http_client
    await app.state.conversation_service.drain()


async def _new_conversation(client: httpx.AsyncClient) -> str:
    response = await client.post("/conversations")
    assert response.status_code == 201
    return str(response.json()["id"])


async def _add_memory(client: httpx.AsyncClient, text: str) -> str:
    response = await client.post("/memories", json={"text": text})
    assert response.status_code == 201
    return str(response.json()["id"])


async def _memory_texts(client: httpx.AsyncClient, query: str) -> list[str]:
    response = await client.get("/memories", params={"q": query})
    return [item["text"] for item in response.json()["items"]]


async def _pending(client: httpx.AsyncClient) -> dict[str, Any]:
    """승인 요청이 생길 때까지 기다렸다가 첫 요청을 내줍니다."""
    async with asyncio.timeout(_WAIT_SECONDS):
        while True:
            items = (await client.get("/approvals/pending")).json()["items"]
            if items:
                return dict(items[0])
            await asyncio.sleep(0.01)


async def _activities(client: httpx.AsyncClient, conversation_id: str) -> list[dict[str, Any]]:
    """이 대화가 남긴 활동 기록을 오래된 것부터 내줍니다."""
    response = await client.get("/activities", params={"limit": 200})
    assert response.status_code == 200
    mine = [item for item in response.json()["items"] if item["conversation_id"] == conversation_id]
    return list(reversed(mine))


def _tool_results(engines: ScriptedEngines) -> list[str]:
    """모델에 마지막으로 보낸 요청에 든 도구 결과의 글을 내줍니다."""
    request = engines.engines[-1].requests[-1]
    return [message.plain_text for message in request.messages if message.role is Role.TOOL]


# ── 바로 수행하는 도구 ─────────────────────────────────────────


async def test_model_is_told_the_builtin_tools_in_a_fixed_order(
    client: httpx.AsyncClient, engines: ScriptedEngines, db_engine: AsyncEngine
) -> None:
    await assign_model(db_engine)
    engines.scripts.extend([text_script("안녕하세요.")])
    conversation_id = await _new_conversation(client)

    await client.post(f"/conversations/{conversation_id}/turns", json={"text": "안녕"})

    request = engines.engines[-1].requests[0]
    assert [tool.name for tool in request.tools] == [
        "get_current_time",
        "search_memories",
        "save_memory",
        "delete_memory",
        "web_search",
        "read_web_page",
        "browser_open",
        "browser_look",
        "browser_click",
        "browser_type",
        "get_system_status",
        "find_files",
        "open_path",
        "create_folder",
        "create_text_file",
        "move_path",
        "copy_path",
        "delete_path",
        "run_shell_command",
        "list_programs",
        "open_program",
        "switch_to_program",
        "close_program",
        "arrange_window",
        "control_media",
        "get_system_settings",
        "change_system_setting",
        "control_power",
        "type_text",
        "read_clipboard",
        "write_clipboard",
        "list_schedules",
        "create_schedule",
        "update_schedule",
        "delete_schedule",
        "run_procedure",
        "get_procedures",
        "save_procedure",
        "delete_procedure",
        "rate_last_answer",
        "set_screen_mode",
        "move_friday_screen",
        "show_window",
        "set_listening",
        "quit_friday",
        "set_speech_style",
        "search_conversations",
        "calculate",
        "get_briefing",
        "set_briefing_place",
        "read_document",
        "look_at_screen",
        "operate_screen",
    ]


async def test_light_change_runs_at_once_and_the_turn_continues(
    client: httpx.AsyncClient, engines: ScriptedEngines, db_engine: AsyncEngine
) -> None:
    await assign_model(db_engine)
    fact = f"분기 보고서 마감은 금요일이다 {uuid.uuid4().hex[:8]}"
    arguments = json.dumps({"text": fact}, ensure_ascii=False)
    engines.scripts.extend(
        [tool_call_script("save_memory", arguments), text_script("기억해 두었습니다.")]
    )
    conversation_id = await _new_conversation(client)

    response = await client.post(
        f"/conversations/{conversation_id}/turns", json={"text": "마감이 금요일인 거 기억해 줘"}
    )

    events = _parse_events(response.text)
    tool_events = [event for event in events if event["type"].startswith("tool.")]
    assert [(event["type"], event["title"], event["is_error"]) for event in tool_events] == [
        ("tool.started", "기억하기", False),
        ("tool.finished", None, False),
    ]
    assert events[-1]["type"] == "turn.completed"
    assert events[-1]["assistant_message"]["text"] == "기억해 두었습니다."
    assert await _memory_texts(client, fact) == [fact]
    assert _tool_results(engines) == ["기억해 두었습니다."]

    [record] = await _activities(client, conversation_id)
    assert record["tool_name"] == "save_memory"
    assert record["target"] == fact
    assert (record["grade"], record["outcome"]) == (1, "succeeded")
    assert record["request_channel"] == "screen"
    assert record["request_text"] == "마감이 금요일인 거 기억해 줘"
    assert record["approval_status"] is None


async def test_saving_the_same_memory_twice_is_not_an_error(
    client: httpx.AsyncClient, engines: ScriptedEngines, db_engine: AsyncEngine
) -> None:
    await assign_model(db_engine)
    fact = f"커피는 디카페인만 마신다 {uuid.uuid4().hex[:8]}"
    await _add_memory(client, fact)
    arguments = json.dumps({"text": fact}, ensure_ascii=False)
    engines.scripts.extend(
        [tool_call_script("save_memory", arguments), text_script("이미 기억하고 있어요.")]
    )
    conversation_id = await _new_conversation(client)

    await client.post(f"/conversations/{conversation_id}/turns", json={"text": "기억해 줘"})

    assert _tool_results(engines) == ["이미 기억하고 있는 내용입니다."]
    assert await _memory_texts(client, fact) == [fact]


async def test_lookup_returns_memories_with_their_ids(
    client: httpx.AsyncClient, engines: ScriptedEngines, db_engine: AsyncEngine
) -> None:
    await assign_model(db_engine)
    marker = uuid.uuid4().hex[:8]
    memory_id = await _add_memory(client, f"고양이 이름은 보리다 {marker}")
    arguments = json.dumps({"query": marker})
    engines.scripts.extend(
        [tool_call_script("search_memories", arguments), text_script("보리예요.")]
    )
    conversation_id = await _new_conversation(client)

    await client.post(f"/conversations/{conversation_id}/turns", json={"text": "고양이 이름?"})

    assert _tool_results(engines) == [f"- [{memory_id}] 고양이 이름은 보리다 {marker}"]
    [record] = await _activities(client, conversation_id)
    assert (record["grade"], record["outcome"], record["result_summary"]) == (0, "succeeded", "1건")


async def test_lookup_in_the_users_words_finds_the_memory_by_its_words(
    client: httpx.AsyncClient, engines: ScriptedEngines, db_engine: AsyncEngine
) -> None:
    await assign_model(db_engine)
    marker = uuid.uuid4().hex[:8]
    memory_id = await _add_memory(client, f"사용자가 좋아하는 계절은 가을{marker}입니다.")
    arguments = json.dumps({"query": f"내가 좋아하는 가을{marker}"})
    engines.scripts.extend(
        [tool_call_script("search_memories", arguments), text_script("가을입니다.")]
    )
    conversation_id = await _new_conversation(client)

    await client.post(f"/conversations/{conversation_id}/turns", json={"text": "좋아하는 계절?"})

    # 말 그대로는 없지만, '내가'와 조사를 뺀 낱말이 모두 든 기억을 찾아 줍니다.
    assert _tool_results(engines) == [
        f"- [{memory_id}] 사용자가 좋아하는 계절은 가을{marker}입니다."
    ]


# ── 승인을 받는 도구 ──────────────────────────────────────────


async def test_irreversible_change_waits_for_approval_on_the_screen(
    client: httpx.AsyncClient, engines: ScriptedEngines, db_engine: AsyncEngine
) -> None:
    await assign_model(db_engine)
    fact = f"지울 기억 {uuid.uuid4().hex[:8]}"
    memory_id = await _add_memory(client, fact)
    arguments = json.dumps({"memory_id": memory_id})
    engines.scripts.extend(
        [tool_call_script("delete_memory", arguments), text_script("지웠습니다.")]
    )
    conversation_id = await _new_conversation(client)

    turn = asyncio.create_task(
        client.post(f"/conversations/{conversation_id}/turns", json={"text": "그 기억 지워 줘"})
    )
    request = await _pending(client)

    # 승인을 기다리는 동안에는 지우지 않습니다.
    assert await _memory_texts(client, fact) == [fact]
    assert (request["title"], request["target"]) == ("기억 지우기", fact)
    assert request["impact"] == "지운 기억은 되돌릴 수 없습니다."
    assert (request["grade"], request["status"]) == (3, "pending")
    assert request["request_text"] == "그 기억 지워 줘"

    decided = await client.post(
        f"/approvals/{request['id']}/decision", json={"decision": "approve"}
    )
    response = await turn

    assert decided.status_code == 200
    assert (decided.json()["status"], decided.json()["decided_via"]) == ("approved", "screen")
    assert _parse_events(response.text)[-1]["assistant_message"]["text"] == "지웠습니다."
    assert await _memory_texts(client, fact) == []
    assert (await client.get("/approvals/pending")).json()["items"] == []

    [record] = await _activities(client, conversation_id)
    assert (record["grade"], record["outcome"]) == (3, "succeeded")
    assert (record["approval_status"], record["approval_channel"]) == ("approved", "screen")
    resolved = (await client.get("/approvals/resolved", params={"limit": 100})).json()["items"]
    assert request["id"] in [item["id"] for item in resolved]


async def test_stopped_turn_records_how_far_it_got_for_the_screen_and_the_model(
    app: FastAPI, client: httpx.AsyncClient, engines: ScriptedEngines, db_engine: AsyncEngine
) -> None:
    await assign_model(db_engine)
    kept = f"남길 기억 {uuid.uuid4().hex[:8]}"
    doomed = f"지울 기억 {uuid.uuid4().hex[:8]}"
    memory_id = await _add_memory(client, doomed)
    engines.scripts.extend(
        [
            tool_call_script("save_memory", json.dumps({"text": kept}, ensure_ascii=False)),
            tool_call_script("delete_memory", json.dumps({"memory_id": memory_id})),
        ]
    )
    conversation_id = await _new_conversation(client)
    service: ConversationService = app.state.conversation_service
    turn = await service.prepare_turn(
        uuid.UUID(conversation_id), TurnRequestBody(text="이건 기억하고 저건 지워 줘")
    )

    async def consume() -> None:
        async with aclosing(service.run_turn(turn)) as events:
            async for _event in events:
                pass

    # 승인을 기다리는 동안 멈춥니다(정지 단추와 같습니다).
    running = asyncio.create_task(consume())
    await _pending(client)
    # 턴이 도는 동안에는 답하는 중이라고 알려, 화면이 저장이 끝난 뒤에 다시 읽게 합니다.
    listing = (await client.get(f"/conversations/{conversation_id}/messages")).json()
    assert (listing["answering"], listing["items"]) == (True, [])
    running.cancel()
    with pytest.raises(asyncio.CancelledError):
        await running

    # 화면에는 어디까지 했는지가 알림으로 남습니다(AG-03).
    listing = (await client.get(f"/conversations/{conversation_id}/messages")).json()
    messages = listing["items"]
    assert listing["answering"] is False
    assert [(item["role"], item["text"]) for item in messages] == [
        ("user", "이건 기억하고 저건 지워 줘"),
        ("notice", ""),
    ]
    assert messages[-1]["stop_report"] == {
        "done": ["기억하기"],
        "failed": [],
        "unfinished": [],
        "skipped": ["기억 지우기"],
    }
    assert await _memory_texts(client, doomed) == [doomed]
    assert (await client.get("/approvals/pending")).json()["items"] == []

    # 다음 턴의 모델은 멈춘 턴이 무엇을 이미 했는지 알림으로 압니다.
    engines.scripts.append(text_script("네."))
    await client.post(f"/conversations/{conversation_id}/turns", json={"text": "어디까지 했어?"})
    request = engines.engines[-1].requests[-1]
    notes = [message.text for message in request.messages if "도중에 멈췄습니다" in message.text]
    assert len(notes) == 1
    assert "마친 일: 기억하기." in notes[0]
    assert "하지 않은 일: 기억 지우기." in notes[0]


async def test_stopped_turn_without_tools_leaves_no_notice(
    app: FastAPI, client: httpx.AsyncClient, engines: ScriptedEngines, db_engine: AsyncEngine
) -> None:
    await assign_model(db_engine)
    engines.scripts.append(text_script("첫 문장입니다. ", "둘째 문장입니다."))
    conversation_id = await _new_conversation(client)
    service: ConversationService = app.state.conversation_service
    turn = await service.prepare_turn(uuid.UUID(conversation_id), TurnRequestBody(text="말해 줘"))

    async with aclosing(service.run_turn(turn)) as events:
        async for event in events:
            if event.type == "answer.delta":
                break

    messages = (await client.get(f"/conversations/{conversation_id}/messages")).json()["items"]
    assert [(item["role"], item["stop_report"]) for item in messages] == [
        ("user", None),
        ("assistant", None),
    ]


async def test_denied_change_is_not_done_and_the_model_is_told(
    client: httpx.AsyncClient, engines: ScriptedEngines, db_engine: AsyncEngine
) -> None:
    await assign_model(db_engine)
    fact = f"남길 기억 {uuid.uuid4().hex[:8]}"
    memory_id = await _add_memory(client, fact)
    arguments = json.dumps({"memory_id": memory_id})
    # 거부한 뒤에 모델이 다시 부르거나 다시 묻지 못하게, 모델을 한 번만 부르고 정해 둔 말로 끝냅니다.
    engines.scripts.append(tool_call_script("delete_memory", arguments))
    conversation_id = await _new_conversation(client)

    turn = asyncio.create_task(
        client.post(f"/conversations/{conversation_id}/turns", json={"text": "그 기억 지워 줘"})
    )
    request = await _pending(client)
    await client.post(f"/approvals/{request['id']}/decision", json={"decision": "deny"})
    response = await turn

    assert await _memory_texts(client, fact) == [fact]
    events = _parse_events(response.text)
    tool_events = [e for e in events if e["type"] == "tool.finished"]
    assert [event["is_error"] for event in tool_events] == [True]
    answer = "".join(e["text"] for e in events if e["type"] == "answer.delta")
    assert answer == "거부하셔서 하지 않았습니다."
    assert events[-1]["type"] == "turn.completed"
    [record] = await _activities(client, conversation_id)
    assert (record["outcome"], record["approval_status"]) == ("denied", "denied")

    # 끝난 요청에는 다시 답할 수 없습니다.
    again = await client.post(f"/approvals/{request['id']}/decision", json={"decision": "approve"})
    assert (again.status_code, again.json()["error"]["code"]) == (409, "approval_already_resolved")
    assert await _memory_texts(client, fact) == [fact]


async def test_deleting_an_unknown_memory_fails_without_asking(
    client: httpx.AsyncClient, engines: ScriptedEngines, db_engine: AsyncEngine
) -> None:
    await assign_model(db_engine)
    for memory_id in (str(uuid.uuid4()), "번호가 아님"):
        arguments = json.dumps({"memory_id": memory_id}, ensure_ascii=False)
        engines.scripts.extend(
            [tool_call_script("delete_memory", arguments), text_script("그런 기억이 없어요.")]
        )
    conversation_id = await _new_conversation(client)

    for _ in range(2):
        await client.post(f"/conversations/{conversation_id}/turns", json={"text": "지워 줘"})

    records = await _activities(client, conversation_id)
    assert [record["outcome"] for record in records] == ["failed", "failed"]
    assert [record["approval_status"] for record in records] == [None, None]


# ── API의 권한과 형식 ────────────────────────────────────────────


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("GET", "/approvals/pending"),
        ("GET", "/approvals/resolved"),
        ("POST", f"/approvals/{uuid.uuid4()}/decision"),
        ("GET", "/activities"),
        ("GET", f"/activities/{uuid.uuid4()}"),
    ],
)
async def test_requests_without_service_token_are_refused(
    app: FastAPI, method: str, path: str
) -> None:
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://backend.test") as anonymous:
        response = await anonymous.request(method, path, json={"decision": "approve"})

    assert response.status_code == 401


async def test_decision_and_activity_requests_are_validated(client: httpx.AsyncClient) -> None:
    unknown = uuid.uuid4()

    missing = await client.post(f"/approvals/{unknown}/decision", json={"decision": "approve"})
    malformed = await client.post(f"/approvals/{unknown}/decision", json={"decision": "maybe"})
    no_activity = await client.get(f"/activities/{unknown}")
    bad_filter = await client.get("/activities", params={"outcome": "exploded"})
    filtered = await client.get(
        "/activities", params={"outcome": ["refused", "denied"], "grade": [2, 3], "limit": 5}
    )

    assert (missing.status_code, missing.json()["error"]["code"]) == (404, "approval_not_found")
    assert malformed.status_code == 422
    assert (no_activity.status_code, no_activity.json()["error"]["code"]) == (
        404,
        "activity_not_found",
    )
    assert bad_filter.status_code == 422
    assert filtered.status_code == 200
    assert all(item["grade"] in (2, 3) for item in filtered.json()["items"])


# ── 시각 도구 ──────────────────────────────────────────────


def _context() -> ToolContext:
    return ToolContext(
        turn_id="t",
        conversation_id=None,
        channel=RequestChannel.SCREEN,
        now=datetime(2026, 12, 1, 4, 31, tzinfo=UTC),
    )


async def test_clock_answers_in_the_users_timezone_by_default() -> None:
    tool = CurrentTimeTool(default_timezone="Asia/Seoul")

    output = await tool.run({}, _context())

    # 시각은 오전·오후를 붙여 첫 줄에, 날짜는 둘째 줄에 따로 적습니다.
    assert output.text.splitlines()[:2] == [
        "시각: 오후 1시 31분",
        "날짜: 2026년 12월 1일 화요일 (Asia/Seoul)",
    ]
    assert output.summary == "2026년 12월 1일 화요일 오후 1시 31분"


async def test_clock_converts_to_another_timezone_and_refuses_unknown_ones() -> None:
    tool = CurrentTimeTool(default_timezone="Asia/Seoul")

    output = await tool.run({"timezone": "America/New_York"}, _context())

    assert output.text.splitlines()[:2] == [
        "시각: 오후 11시 31분",
        "날짜: 2026년 11월 30일 월요일 (America/New_York)",
    ]
    with pytest.raises(ToolError, match="알 수 없는 시간대"):
        await tool.run({"timezone": "Mars/Olympus"}, _context())


# ── 알람과 예약 (SC-01, SC-04) ─────────────────────────────────


async def _schedule_titles(client: httpx.AsyncClient) -> list[str]:
    response = await client.get("/schedules")
    assert response.status_code == 200
    return [item["title"] for item in response.json()["items"]]


async def _delete_schedules(client: httpx.AsyncClient) -> None:
    for item in (await client.get("/schedules")).json()["items"]:
        await client.delete(f"/schedules/{item['id']}")


async def test_an_alarm_asked_in_a_turn_is_set_at_once(
    client: httpx.AsyncClient, engines: ScriptedEngines, db_engine: AsyncEngine
) -> None:
    await assign_model(db_engine)
    await _delete_schedules(client)
    title = f"기상 {uuid.uuid4().hex[:8]}"
    arguments = json.dumps(
        {"kind": "alarm", "when": "매일 아침 7시", "title": title}, ensure_ascii=False
    )
    engines.scripts.extend(
        [tool_call_script("create_schedule", arguments), text_script("매일 오전 7시에 깨울게요.")]
    )
    conversation_id = await _new_conversation(client)

    try:
        await client.post(
            f"/conversations/{conversation_id}/turns", json={"text": "매일 아침 7시에 깨워 줘"}
        )

        assert await _schedule_titles(client) == [title]
        [result] = _tool_results(engines)
        assert f'알람 "{title}"을(를) 맞췄습니다. 때: 매일 오전 7시.' in result
        [record] = await _activities(client, conversation_id)
        assert (record["tool_name"], record["grade"], record["outcome"]) == (
            "create_schedule",
            1,
            "succeeded",
        )
        assert record["target"] == f"{title} · 매일 오전 7시"
        assert record["approval_status"] is None
    finally:
        await _delete_schedules(client)


async def test_a_command_schedule_waits_for_approval_and_is_not_made_when_denied(
    client: httpx.AsyncClient, engines: ScriptedEngines, db_engine: AsyncEngine
) -> None:
    await assign_model(db_engine)
    await _delete_schedules(client)
    arguments = json.dumps(
        {"kind": "command", "when": "매일 8시", "command": "오늘의 뉴스를 요약해 줘"},
        ensure_ascii=False,
    )
    engines.scripts.extend(
        [tool_call_script("create_schedule", arguments), text_script("예약하지 않았습니다.")]
    )
    conversation_id = await _new_conversation(client)

    try:
        turn = asyncio.create_task(
            client.post(
                f"/conversations/{conversation_id}/turns",
                json={"text": "매일 8시에 뉴스 요약해 줘"},
            )
        )
        request = await _pending(client)

        assert (request["title"], request["target"]) == ("명령 예약 만들기", "매일 오전 8시")
        assert request["detail"] == "오늘의 뉴스를 요약해 줘"
        assert (request["grade"], request["status"]) == (2, "pending")
        assert await _schedule_titles(client) == []

        await client.post(f"/approvals/{request['id']}/decision", json={"decision": "deny"})
        await turn

        assert await _schedule_titles(client) == []
        [record] = await _activities(client, conversation_id)
        assert (record["grade"], record["approval_status"]) == (2, "denied")
    finally:
        await _delete_schedules(client)
