"""
@file test_tools_api.py
@description 도구 목록 API(SVC-TOOL-01)가 등록된 도구의 묶음과 기본 등급을 그대로 알리는지 확인합니다. 도구 창(FW-06)이 씁니다.
@module backend.tests.test_tools_api
"""

from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.tests.conftest import AGENT_TOKEN
from shared.domain.tools import PermissionGrade, ToolGroup
from shared.protocol.service_token import build_authorization_value

_PATH = "/tools"


def test_tools_are_listed_in_the_order_they_were_registered(
    app: FastAPI, client: TestClient, web_headers: dict[str, str]
) -> None:
    response = client.get(_PATH, headers=web_headers)

    assert response.status_code == 200
    items = response.json()["items"]
    registered = [tool.spec.name for tool in app.state.tool_registry.all()]
    assert [item["name"] for item in items] == registered
    assert items[0] == {
        "name": "get_current_time",
        "title": "시각 알아보기",
        "group": "lookup",
        "base_grade": 0,
    }


def test_each_tool_reports_the_grade_the_gateway_starts_from(
    app: FastAPI, client: TestClient, web_headers: dict[str, str]
) -> None:
    items = client.get(_PATH, headers=web_headers).json()["items"]

    # 화면에 보이는 등급이 게이트웨이가 실제로 쓰는 값과 같아야 합니다.
    for item in items:
        spec = app.state.tool_registry.get(item["name"]).spec
        assert item["base_grade"] == int(spec.base_grade)
        assert item["group"] == spec.group.value
        assert item["title"] == spec.title
    grades = {item["name"]: item["base_grade"] for item in items}
    assert grades["run_shell_command"] == PermissionGrade.REVERSIBLE
    assert grades["delete_path"] == PermissionGrade.REVERSIBLE
    assert grades["delete_memory"] == PermissionGrade.IRREVERSIBLE


def test_every_group_has_at_least_one_tool(client: TestClient, web_headers: dict[str, str]) -> None:
    items = client.get(_PATH, headers=web_headers).json()["items"]

    # 묶음은 속한 도구가 생길 때 더합니다. 빈 묶음이 있으면 화면에 빈 줄이 생깁니다.
    # MCP 서버의 도구는 이 목록에 넣지 않고 MCP 서버 목록에서 따로 보입니다.
    builtin_groups = {group.value for group in ToolGroup} - {ToolGroup.MCP.value}
    assert {item["group"] for item in items} == builtin_groups


def test_tool_descriptions_and_schemas_are_not_exposed(
    client: TestClient, web_headers: dict[str, str]
) -> None:
    items = client.get(_PATH, headers=web_headers).json()["items"]

    assert all(set(item) == {"name", "title", "group", "base_grade"} for item in items)


def test_the_web_service_token_is_required(client: TestClient) -> None:
    anonymous = client.get(_PATH)
    as_agent = client.get(_PATH, headers={"Authorization": build_authorization_value(AGENT_TOKEN)})

    assert anonymous.status_code == 401
    assert as_agent.status_code == 401
