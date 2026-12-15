"""
@file typed_paths.py
@description 실행 루프 — 사용자가 적은 Windows 경로를 모델이 바꿔 쓴 것을 도구 인자에서 되돌립니다.
@module harness.loop.typed_paths

모델은 `\\_`를 마크다운의 밑줄 이스케이프로 읽고 `_`로 옮겨 쓸 때가 있습니다. 그러면
`C:\\Agent\\Friday\\_check`가 `C:\\Agent\\Friday_check`가 되어 엉뚱한 곳에 폴더와 파일이 생깁니다.
사용자가 적은 경로에서 `\\_`의 `\\`만 빠진 꼴이 인자에 들어 있으면 사용자가 적은 대로 되돌립니다.
"""

import re
from typing import Any

from harness.messages import ToolCall

# 드라이브 문자로 시작하는 Windows 경로. 뒤에 붙은 조사나 문장 부호는 아래에서 앞부분만 견주어 걸러 냅니다.
_TYPED_PATH = re.compile(r"[A-Za-z]:\\\S*")
# 마크다운이 이스케이프로 읽는 꼴.
_ESCAPED_UNDERSCORE = "\\_"
# 경로의 한 부분이 끝나는 자리. 여기서 끝나야 같은 경로로 봅니다.
_BOUNDARY = frozenset("\\/\"' \t\r\n")


def _escaped_prefixes(text: str) -> list[str]:
    """
    사용자가 적은 경로 가운데 `\\_`가 든 것의 앞부분들을 긴 것부터 모읍니다.

    @param text: 사용자가 적은 글
    @returns: `\\_`를 품은 앞부분들. 같은 경로가 여럿이면 한 번만 넣습니다.
    """
    prefixes: list[str] = []
    for path in _TYPED_PATH.findall(text):
        first = path.find(_ESCAPED_UNDERSCORE)
        if first < 0:
            continue
        # 뒤에 붙은 조사를 모르므로, 첫 `\\_`까지는 꼭 품는 앞부분을 긴 것부터 모두 견줍니다.
        shortest = first + len(_ESCAPED_UNDERSCORE)
        for end in range(len(path), shortest - 1, -1):
            prefix = path[:end]
            if prefix not in prefixes:
                prefixes.append(prefix)
    return prefixes


def _restore(value: str, prefixes: list[str]) -> str:
    """글 하나에서 `\\`가 빠진 경로를 사용자가 적은 대로 되돌립니다."""
    for typed in prefixes:
        changed = typed.replace(_ESCAPED_UNDERSCORE, "_")
        start = value.find(changed)
        if start < 0:
            continue
        # 경로의 한 부분이 끝나는 자리에서 끝나야 같은 경로입니다(`Friday_checklist`는 다른 이름).
        end = start + len(changed)
        is_whole_part = end == len(value) or value[end] in _BOUNDARY
        if not is_whole_part:
            continue
        return value[:start] + typed + value[end:]
    return value


def _restore_any(value: Any, prefixes: list[str]) -> Any:
    """인자의 값 하나를 훑습니다. 글은 되돌리고, 목록과 사전은 안쪽까지 봅니다."""
    if isinstance(value, str):
        return _restore(value, prefixes)
    if isinstance(value, list):
        return [_restore_any(item, prefixes) for item in value]
    if isinstance(value, dict):
        return {key: _restore_any(item, prefixes) for key, item in value.items()}
    return value


def restore_typed_paths(call: ToolCall, typed_text: str) -> ToolCall:
    """
    사용자가 적은 경로에서 `\\_`의 `\\`가 빠진 꼴이 도구 인자에 있으면 사용자가 적은 대로 되돌립니다.

    @param call: 모델이 부른 도구
    @param typed_text: 이번 턴에 사용자가 적은 글
    @returns: 고친 호출. 고칠 것이 없으면 받은 호출 그대로
    """
    prefixes = _escaped_prefixes(typed_text)
    if not prefixes:
        return call
    arguments = _restore_any(call.arguments, prefixes)
    if arguments == call.arguments:
        return call
    return call.model_copy(update={"arguments": arguments})
