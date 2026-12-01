"""
@file output_parser.py
@description 출력 해석(HRN-PARSE-01, 03) — 조각으로 온 도구 호출을 모아 호출 하나하나로 만듭니다.
@module harness.parsing.output_parser

엔진 기능이나 범용 형식으로 도구를 넘기는 모델은 엔진이 호출을 읽어 조각으로 줍니다.
여기서는 그 조각을 이어 붙이고 인자를 검사합니다. 글 규약 방식의 해석은 도구 단계(P3)에서 더합니다.
"""

import json
import uuid
from dataclasses import dataclass, field

from harness.engines.ports import ToolCallDelta
from harness.messages import ToolCall

_GENERATED_ID_LENGTH = 12


class ToolCallFormatError(Exception):
    """모델이 적은 도구 호출의 형식이 틀렸을 때의 오류. 한 번은 다시 시도합니다."""


@dataclass
class _PartialCall:
    """아직 다 오지 않은 도구 호출 하나."""

    id: str | None = None
    name: str | None = None
    arguments: list[str] = field(default_factory=list)


class ToolCallAccumulator:
    """도구 호출의 조각을 모으는 수집기."""

    def __init__(self) -> None:
        self._calls: dict[int, _PartialCall] = {}

    @property
    def has_calls(self) -> bool:
        """도구 호출 조각이 하나라도 왔는지."""
        return bool(self._calls)

    def add(self, delta: ToolCallDelta) -> None:
        """
        조각 하나를 더합니다.

        @param delta: 엔진이 준 도구 호출 조각
        """
        call = self._calls.setdefault(delta.index, _PartialCall())
        if delta.id:
            call.id = delta.id
        if delta.name:
            call.name = delta.name
        if delta.arguments:
            call.arguments.append(delta.arguments)

    def build(self) -> tuple[ToolCall, ...]:
        """
        모은 조각으로 도구 호출을 만듭니다.

        @returns 호출 순서대로 놓은 도구 호출
        @raises ToolCallFormatError 이름이 없거나 인자가 JSON 객체가 아닐 때
        """
        calls: list[ToolCall] = []
        for index in sorted(self._calls):
            partial = self._calls[index]
            if not partial.name:
                raise ToolCallFormatError("도구 호출에 도구 이름이 없습니다")

            # 인자: 빈 글은 인자 없음으로 보고, 아니면 JSON 객체여야 합니다.
            raw_arguments = "".join(partial.arguments).strip()
            try:
                arguments = json.loads(raw_arguments) if raw_arguments else {}
            except json.JSONDecodeError as error:
                raise ToolCallFormatError(
                    f"{partial.name} 호출의 인자를 읽을 수 없습니다"
                ) from error
            if not isinstance(arguments, dict):
                raise ToolCallFormatError(f"{partial.name} 호출의 인자가 객체가 아닙니다")

            # 호출 번호: 엔진이 주지 않으면 만들어 붙입니다.
            call_id = partial.id or f"call_{uuid.uuid4().hex[:_GENERATED_ID_LENGTH]}"
            calls.append(ToolCall(id=call_id, name=partial.name, arguments=arguments))
        return tuple(calls)
