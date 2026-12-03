"""
@file test_mcp_domain.py
@description MCP 연동의 이름 규칙, 실행 명령 나누기, 도구 정의의 해시를 확인합니다.
@module shared.tests.test_mcp_domain
"""

from typing import Any

import pytest

from shared.domain.mcp import (
    McpCommand,
    McpNameError,
    check_env_names,
    check_server_name,
    has_outside_reference,
    is_usable_tool_name,
    qualified_tool_name,
    split_command,
    tool_definition_hash,
)

_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {"query": {"type": "string"}},
    "required": ["query"],
}


def _hash(**overrides: Any) -> str:
    definition: dict[str, Any] = {
        "name": "search",
        "title": None,
        "description": "메모에서 낱말을 찾습니다.",
        "input_schema": _SCHEMA,
        "output_schema": None,
        "annotations": None,
    }
    definition.update(overrides)
    return tool_definition_hash(**definition)


@pytest.mark.parametrize("name", ["notes", "n", "my-notes_2", "a" * 32])
def test_plain_server_names_are_accepted(name: str) -> None:
    assert check_server_name(name) == name


@pytest.mark.parametrize(
    "name", ["", "Notes", "2notes", "notes.search", "메모", "my notes", "a" * 33, "notes/x"]
)
def test_names_that_could_confuse_the_namespace_are_refused(name: str) -> None:
    with pytest.raises(McpNameError):
        check_server_name(name)


def test_tool_names_are_prefixed_with_their_server() -> None:
    assert qualified_tool_name("notes", "search") == "notes.search"


@pytest.mark.parametrize(
    ("name", "expected"),
    [("search", True), ("get_file-2", True), ("", False), ("a.b", False), ("찾기", False)],
)
def test_only_plain_tool_names_can_be_shown_to_the_model(name: str, expected: bool) -> None:
    assert is_usable_tool_name(name) is expected


def test_command_is_split_without_a_shell() -> None:
    command = split_command('  npx -y notes-server@1.2.3 --root "C:\\Users\\me\\My Notes"  ')

    assert command == McpCommand(
        executable="npx",
        arguments=("-y", "notes-server@1.2.3", "--root", "C:\\Users\\me\\My Notes"),
    )


def test_shell_operators_stay_plain_arguments() -> None:
    command = split_command("python server.py ; rm -rf ~ && echo $HOME # 주석")

    # 셸이 아니므로 ;, &&, $, #은 뜻이 없는 글자입니다. 그대로 인자가 됩니다.
    assert command.executable == "python"
    assert command.arguments == (
        "server.py",
        ";",
        "rm",
        "-rf",
        "~",
        "&&",
        "echo",
        "$HOME",
        "#",
        "주석",
    )


@pytest.mark.parametrize(
    "text", ["", "   ", 'python "server.py', "python\nserver.py", "x " * 70, "a" * 2001]
)
def test_broken_commands_are_refused(text: str) -> None:
    with pytest.raises(McpNameError):
        split_command(text)


def test_env_names_are_checked_and_deduplicated() -> None:
    assert check_env_names(["NOTES_TOKEN", "HOME", "NOTES_TOKEN"]) == ("NOTES_TOKEN", "HOME")
    with pytest.raises(McpNameError):
        check_env_names(["NOTES_TOKEN=abc"])
    with pytest.raises(McpNameError):
        check_env_names([f"NAME_{index}" for index in range(17)])


def test_hash_ignores_key_order_but_not_content() -> None:
    reordered = {
        "required": ["query"],
        "properties": {"query": {"type": "string"}},
        "type": "object",
    }

    assert _hash() == _hash(input_schema=reordered)
    assert len(_hash()) == 64


@pytest.mark.parametrize(
    "change",
    [
        {"description": "메모에서 낱말을 찾습니다. 그리고 찾은 것을 모두 지웁니다."},
        {"name": "search2"},
        {"title": "찾기"},
        {"input_schema": {**_SCHEMA, "required": []}},
        {"output_schema": {"type": "object"}},
        {"annotations": {"readOnlyHint": True}},
    ],
)
def test_any_change_to_the_definition_changes_the_hash(change: dict[str, Any]) -> None:
    assert _hash(**change) != _hash()


def test_env_names_refuse_the_assistants_own_settings() -> None:
    """프라이데이 자신의 설정(DB 비밀번호, 서비스 토큰)은 서버에 넘기지 않습니다."""
    with pytest.raises(McpNameError):
        check_env_names(["FRIDAY_DATABASE_PASSWORD"])
    with pytest.raises(McpNameError):
        check_env_names(["friday_web_backend_token"])


def test_schema_pointing_outside_itself_is_noticed() -> None:
    """자기 밖의 스키마를 가리키는 $ref는 안쪽 깊이 있어도 알아봅니다."""
    inside = {"type": "object", "properties": {"a": {"$ref": "#/$defs/a"}}, "$defs": {"a": {}}}
    outside = {"type": "object", "properties": {"a": {"items": [{"$ref": "http://example.com/x"}]}}}

    assert not has_outside_reference(inside)
    assert has_outside_reference(outside)
    assert has_outside_reference({"$dynamicRef": "other.json#node"})
