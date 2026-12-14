"""
@file env_file.py
@description 설치(DEP-INST-01) — `.env`를 `.env.example`에서 만들고, 비어 있는 비밀 값을 채우는 계산입니다.
@module deploy.env_file

파일을 읽고 쓰는 일은 단계(`deploy.steps.env_setup`)가 하고, 여기는 글을 받아 글을 돌려주기만 합니다.
이미 값이 있는 줄은 건드리지 않습니다. 값은 어디에도 출력하지 않습니다(규칙 8).
"""

import re
from collections.abc import Mapping

# 설치할 때 만들어 넣는 비밀 값. 서비스 토큰은 연결마다 서로 달라야 합니다.
DATABASE_PASSWORD_KEY = "FRIDAY_DB_PASSWORD"  # noqa: S105 - 환경변수의 이름이지 값이 아닙니다.
SERVICE_TOKEN_KEYS = (
    "FRIDAY_IF02_WEB_BACKEND_TOKEN",
    "FRIDAY_IF03_AGENT_BACKEND_TOKEN",
    "FRIDAY_IF08_SCHEDULER_AGENT_TOKEN",
)
SECRET_KEYS = (DATABASE_PASSWORD_KEY, *SERVICE_TOKEN_KEYS)

_ASSIGNMENT = re.compile(r"^(?P<key>[A-Z][A-Z0-9_]*)=(?P<value>.*)$")


def read_values(text: str) -> dict[str, str]:
    """
    `.env`의 글에서 켜져 있는 변수와 값을 읽습니다. 주석으로 꺼 둔 줄은 읽지 않습니다.

    @param text: `.env`의 내용
    @returns: 변수 이름으로 찾는 값. 같은 이름이 여러 번이면 마지막 줄의 값
    """
    values: dict[str, str] = {}
    for line in text.splitlines():
        match = _ASSIGNMENT.match(line.strip())
        if match is not None:
            values[match.group("key")] = match.group("value").strip()
    return values


def missing_secrets(text: str) -> list[str]:
    """
    값이 비어 있거나 줄이 없는 비밀 값의 이름을 찾습니다.

    @param text: `.env`의 내용
    @returns: 채워야 하는 변수의 이름. `SECRET_KEYS`의 순서
    """
    values = read_values(text)
    return [key for key in SECRET_KEYS if not values.get(key)]


def repeated_tokens(text: str) -> list[str]:
    """
    다른 연결과 같은 값을 쓰는 서비스 토큰의 이름을 찾습니다.

    @param text: `.env`의 내용
    @returns: 값이 겹치는 변수의 이름
    """
    values = read_values(text)
    tokens = {key: values.get(key, "") for key in SERVICE_TOKEN_KEYS}
    filled = [value for value in tokens.values() if value]
    return [key for key, value in tokens.items() if value and filled.count(value) > 1]


def fill_values(text: str, new_values: Mapping[str, str]) -> str:
    """
    비어 있는 변수에만 값을 채웁니다. 줄이 없는 변수는 끝에 더합니다.

    @param text: `.env`의 내용
    @param new_values: 변수 이름과 채울 값
    @returns: 채운 뒤의 내용. 주석과 줄의 순서는 그대로입니다.
    """
    remaining = dict(new_values)
    lines: list[str] = []
    for line in text.splitlines():
        match = _ASSIGNMENT.match(line.strip())
        if match is None or match.group("key") not in remaining:
            lines.append(line)
            continue
        key = match.group("key")
        is_empty = not match.group("value").strip()
        lines.append(f"{key}={remaining[key]}" if is_empty else line)
        del remaining[key]

    # 예시 파일에 줄이 없던 변수는 끝에 더합니다.
    lines.extend(f"{key}={value}" for key, value in remaining.items())
    return "\n".join(lines) + "\n"


def set_values(text: str, values: Mapping[str, str]) -> str:
    """
    변수의 값을 바꿔 적습니다. 값이 이미 있어도 바꾸고, 줄이 없는 변수는 끝에 더합니다.

    `.env`를 처음 만들 때 예시 파일의 값을 설치 방식에 맞는 값으로 바꾸는 데 씁니다.

    @param text: `.env`의 내용
    @param values: 변수 이름과 적을 값
    @returns: 바꾼 뒤의 내용. 주석과 줄의 순서는 그대로입니다.
    """
    remaining = dict(values)
    lines: list[str] = []
    for line in text.splitlines():
        match = _ASSIGNMENT.match(line.strip())
        if match is None or match.group("key") not in remaining:
            lines.append(line)
            continue
        key = match.group("key")
        lines.append(f"{key}={remaining.pop(key)}")

    lines.extend(f"{key}={value}" for key, value in remaining.items())
    return "\n".join(lines) + "\n"
