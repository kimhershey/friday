"""
@file env_text.py
@description 설정 — `.env`의 글을 읽고, 변수의 값을 바꿔 적는 계산입니다.
@module shared.config.env_text

파일을 읽고 쓰는 일은 부르는 쪽이 하고, 여기는 글을 받아 글을 돌려주기만 합니다. 주석과 줄의 순서는 그대로
둡니다. 값은 어디에도 출력하지 않습니다(규칙 8). 설치(deploy)와 작업 실행기가 함께 씁니다.
"""

import re
from collections.abc import Mapping

ENV_ASSIGNMENT = re.compile(r"^(?P<key>[A-Z][A-Z0-9_]*)=(?P<value>.*)$")


def read_values(text: str) -> dict[str, str]:
    """
    `.env`의 글에서 켜져 있는 변수와 값을 읽습니다. 주석으로 꺼 둔 줄은 읽지 않습니다.

    @param text: `.env`의 내용
    @returns: 변수 이름으로 찾는 값. 같은 이름이 여러 번이면 마지막 줄의 값
    """
    values: dict[str, str] = {}
    for line in text.splitlines():
        match = ENV_ASSIGNMENT.match(line.strip())
        if match is not None:
            values[match.group("key")] = match.group("value").strip()
    return values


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
        match = ENV_ASSIGNMENT.match(line.strip())
        if match is None or match.group("key") not in remaining:
            lines.append(line)
            continue
        key = match.group("key")
        lines.append(f"{key}={remaining.pop(key)}")

    lines.extend(f"{key}={value}" for key, value in remaining.items())
    return "\n".join(lines) + "\n"
