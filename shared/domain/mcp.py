"""
@file mcp.py
@description 공용 낱말(CMN) — MCP 연동의 낱말과 규칙입니다: 서버와 도구의 상태, 이름, 도구 정의의 해시, 실행 명령 나누기.
@module shared.domain.mcp

DB도 프로세스도 건드리지 않는 순수한 계산입니다. 승인한 도구 정의가 바뀌었는지는 여기의 해시 하나로 판단합니다.
"""

import hashlib
import json
import re
import shlex
from dataclasses import dataclass
from enum import StrEnum
from typing import Any

# 서버 이름은 도구 이름의 앞머리가 되므로 짧고 단순하게 둡니다(예: notes).
_SERVER_NAME_PATTERN = re.compile(r"^[a-z][a-z0-9_-]{0,31}$")
# 서버가 알려 준 도구 이름 가운데 모델에 알려 줄 수 있는 모양.
_TOOL_NAME_PATTERN = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
# 넘겨줄 환경변수의 이름.
_ENV_NAME_PATTERN = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,127}$")

# 서버 이름과 도구 이름 사이에 넣는 글자. 내장 도구의 이름에는 이 글자가 없어 겹치지 않습니다.
NAMESPACE_SEPARATOR = "."

# 프라이데이 자신의 설정이 든 환경변수의 앞머리. DB 비밀번호와 서비스 토큰이 여기에 있어 서버에 넘기지 않습니다.
RESERVED_ENV_PREFIX = "FRIDAY_"

MAX_COMMAND_CHARACTERS = 2000
MAX_COMMAND_PARTS = 64
MAX_ENV_NAMES = 16


class McpTransport(StrEnum):
    """서버와 말하는 길. 지금은 이 PC에서 띄운 프로세스의 표준 입출력 하나입니다(D8)."""

    STDIO = "stdio"


class McpServerStatus(StrEnum):
    """
    MCP 서버의 상태.

    REVIEW_NEEDED는 등록했지만 도구를 아직 검토하지 않은 상태, ENABLED는 쓰는 중, DISABLED는 꺼 둔 상태입니다.
    """

    REVIEW_NEEDED = "review_needed"
    ENABLED = "enabled"
    DISABLED = "disabled"


class McpToolState(StrEnum):
    """
    MCP 도구 하나의 상태.

    UNREVIEWED는 아직 검토하지 않음, APPROVED는 쓰기로 하고 정의를 고정함, EXCLUDED는 쓰지 않기로 함,
    CHANGED는 승인한 뒤에 정의가 바뀌어 막음, UNUSABLE은 이름이나 입력 형식이 쓸 수 없는 모양입니다.
    """

    UNREVIEWED = "unreviewed"
    APPROVED = "approved"
    EXCLUDED = "excluded"
    CHANGED = "changed"
    UNUSABLE = "unusable"


class McpNameError(ValueError):
    """서버 이름, 환경변수 이름, 실행 명령이 받아들일 수 없는 모양일 때의 오류."""


@dataclass(frozen=True)
class McpCommand:
    """
    서버를 띄우는 명령.

    @param executable: 실행 파일
    @param arguments: 실행 파일에 넘기는 인자
    """

    executable: str
    arguments: tuple[str, ...]


def check_server_name(name: str) -> str:
    """
    서버 이름이 쓸 수 있는 모양인지 확인합니다.

    @param name: 사용자가 적은 이름
    @returns 확인한 이름
    @raises McpNameError 영문 소문자로 시작하는 32자 이내의 영문 소문자, 숫자, 밑줄, 붙임표가 아닐 때
    """
    if _SERVER_NAME_PATTERN.fullmatch(name) is None:
        raise McpNameError(
            "서버 이름은 영문 소문자로 시작하고, 영문 소문자, 숫자, 밑줄, 붙임표로 32자까지 씁니다"
        )
    return name


def check_env_names(names: list[str]) -> tuple[str, ...]:
    """
    서버에 넘겨줄 환경변수의 이름을 확인합니다. 값은 받지도 저장하지도 않습니다(규칙 8).

    @param names: 환경변수의 이름들
    @returns 겹친 것을 뺀 이름들(적은 순서)
    @raises McpNameError 이름이 환경변수의 모양이 아니거나, 너무 많거나, 프라이데이 자신의 설정일 때
    """
    unique = tuple(dict.fromkeys(names))
    if len(unique) > MAX_ENV_NAMES:
        raise McpNameError(f"넘겨줄 환경변수는 {MAX_ENV_NAMES}개까지 적습니다")
    for name in unique:
        if _ENV_NAME_PATTERN.fullmatch(name) is None:
            raise McpNameError(f"환경변수의 이름이 아닙니다: {name[:40]}")
        if name.upper().startswith(RESERVED_ENV_PREFIX):
            raise McpNameError(f"프라이데이 자신의 설정은 서버에 넘기지 않습니다: {name[:40]}")
    return unique


def split_command(text: str) -> McpCommand:
    """
    사용자가 한 줄로 적은 실행 명령을 실행 파일과 인자로 나눕니다. 셸을 거치지 않습니다.

    따옴표로 빈칸이 든 인자를 묶을 수 있고, 역슬래시는 Windows 경로에 쓰이므로 글자 그대로 둡니다.

    @param text: 실행 명령 한 줄(예: `npx -y some-server@1.2.3 "C:\\Users\\me\\My Notes"`)
    @returns 실행 파일과 인자
    @raises McpNameError 비었거나, 너무 길거나, 따옴표가 닫히지 않았을 때
    """
    stripped = text.strip()
    if not stripped:
        raise McpNameError("실행 명령을 적어 주세요")
    if len(stripped) > MAX_COMMAND_CHARACTERS:
        raise McpNameError(f"실행 명령은 {MAX_COMMAND_CHARACTERS}자까지 적습니다")
    if "\n" in stripped or "\r" in stripped or "\x00" in stripped:
        raise McpNameError("실행 명령은 한 줄로 적습니다")

    # 역슬래시를 탈출 글자로 보지 않게 하고, 빈칸으로만 나눕니다.
    lexer = shlex.shlex(stripped, posix=True)
    lexer.whitespace_split = True
    lexer.escape = ""
    lexer.commenters = ""
    try:
        parts = list(lexer)
    except ValueError as error:
        raise McpNameError("실행 명령의 따옴표가 닫히지 않았습니다") from error

    if not parts or not parts[0]:
        raise McpNameError("실행 명령을 적어 주세요")
    if len(parts) > MAX_COMMAND_PARTS:
        raise McpNameError(f"실행 명령의 인자는 {MAX_COMMAND_PARTS - 1}개까지 적습니다")
    return McpCommand(executable=parts[0], arguments=tuple(parts[1:]))


def is_usable_tool_name(name: str) -> bool:
    """서버가 알려 준 도구 이름이 모델에 알려 줄 수 있는 모양인지."""
    return _TOOL_NAME_PATTERN.fullmatch(name) is not None


def has_outside_reference(schema: Any) -> bool:
    """
    JSON 스키마가 자기 밖의 스키마를 가리키는지 봅니다($ref가 #으로 시작하지 않는 것).

    그런 스키마로 인자를 확인하면 검증기가 그 주소를 읽으러 나갈 수 있어, 그런 도구는 쓰지 않습니다.

    @param schema: 서버가 알려 준 스키마(안쪽까지 내려가며 봅니다)
    """
    if isinstance(schema, dict):
        for key, value in schema.items():
            is_reference = key in ("$ref", "$dynamicRef") and isinstance(value, str)
            if is_reference and not value.startswith("#"):
                return True
            if has_outside_reference(value):
                return True
        return False
    if isinstance(schema, list):
        return any(has_outside_reference(item) for item in schema)
    return False


def qualified_tool_name(server_name: str, tool_name: str) -> str:
    """
    도구 등록부에 올릴 이름을 만듭니다. 서버마다 이름공간이 달라 다른 서버나 내장 도구와 겹치지 않습니다.

    @param server_name: 서버 이름
    @param tool_name: 서버가 알려 준 도구 이름
    @returns 예: notes.search
    """
    return f"{server_name}{NAMESPACE_SEPARATOR}{tool_name}"


def tool_definition_hash(
    *,
    name: str,
    title: str | None,
    description: str | None,
    input_schema: dict[str, Any],
    output_schema: dict[str, Any] | None,
    annotations: dict[str, Any] | None,
) -> str:
    """
    도구 정의 전체의 해시를 냅니다. 승인한 뒤에 정의가 한 글자라도 바뀌면 값이 달라집니다.

    열쇠의 순서와 빈칸은 뜻이 같으므로 맞춘 뒤에 셈합니다.

    @returns SHA-256의 16진 글자 64자
    """
    definition = {
        "name": name,
        "title": title,
        "description": description,
        "input_schema": input_schema,
        "output_schema": output_schema,
        "annotations": annotations,
    }
    canonical = json.dumps(definition, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()
