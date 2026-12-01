"""
@file tool_arguments.py
@description 도구 게이트웨이(SVC-TOOL-02) — 모델이 넘긴 인자의 형식을 확인하고, 기록에 남길 때 비밀 값을 가립니다.
@module backend.app.services.tool_arguments

형식이 틀린 호출은 실행하지 않고 무엇이 틀렸는지 모델에 돌려줍니다.
"""

import re
from typing import Any

from jsonschema import Draft202012Validator
from jsonschema.exceptions import SchemaError

# 모델에 돌려주는 형식 오류의 최대 수. 많이 틀려도 앞의 것만 알립니다.
_MAX_ERRORS = 5
# 가린 자리에 적는 글.
MASK = "***"
# 이름만으로 비밀 값이라고 보는 인자.
_SECRET_NAME = re.compile(
    r"pass(word|wd|phrase)?$|secret|token|api[-_]?key|authorization|credential|(?:^|[_-])pin(?:$|[_-])",
    re.IGNORECASE,
)


class InvalidToolSchemaError(Exception):
    """도구의 인자 스키마가 JSON 스키마가 아닐 때의 오류."""


def check_schema(name: str, schema: dict[str, Any]) -> None:
    """
    도구의 인자 스키마가 올바른 JSON 스키마인지 확인합니다. 등록할 때 한 번 봅니다.

    @param name: 도구 이름(오류 글에 씁니다)
    @param schema: 인자의 JSON 스키마
    @raises InvalidToolSchemaError: 스키마가 틀렸을 때
    """
    try:
        Draft202012Validator.check_schema(schema)
    except SchemaError as error:
        raise InvalidToolSchemaError(
            f"'{name}' 도구의 인자 스키마가 틀렸습니다: {error.message}"
        ) from error


def validate_arguments(schema: dict[str, Any], arguments: dict[str, Any]) -> list[str]:
    """
    인자가 스키마에 맞는지 확인합니다.

    @param schema: 인자의 JSON 스키마
    @param arguments: 모델이 넘긴 인자
    @returns: 틀린 곳을 적은 글들. 맞으면 빈 목록
    """
    validator = Draft202012Validator(schema)
    errors = sorted(validator.iter_errors(arguments), key=lambda error: list(error.path))

    problems: list[str] = []
    for error in errors[:_MAX_ERRORS]:
        location = ".".join(str(part) for part in error.path)
        problems.append(f"{location}: {error.message}" if location else error.message)
    return problems


def _is_secret_name(name: str, secret_fields: frozenset[str]) -> bool:
    """인자의 이름이 비밀 값을 가리키는지 봅니다."""
    return name in secret_fields or _SECRET_NAME.search(name) is not None


def _mask_value(value: Any, secret_fields: frozenset[str]) -> Any:
    """값 안쪽까지 내려가며 비밀 값을 가립니다."""
    if isinstance(value, dict):
        return mask_secrets(value, secret_fields)
    if isinstance(value, list):
        return [_mask_value(item, secret_fields) for item in value]
    return value


def mask_secrets(arguments: dict[str, Any], secret_fields: frozenset[str]) -> dict[str, Any]:
    """
    활동 기록과 승인 요청에 남길 인자를 만듭니다. 비밀 값은 가립니다(규칙 8).

    @param arguments: 모델이 넘긴 인자
    @param secret_fields: 도구가 비밀 값이라고 알려 준 인자의 이름
    @returns: 비밀 값을 가린 새 인자
    """
    masked: dict[str, Any] = {}
    for name, value in arguments.items():
        if _is_secret_name(name, secret_fields):
            masked[name] = MASK
            continue
        masked[name] = _mask_value(value, secret_fields)
    return masked
