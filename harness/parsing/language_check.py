"""
@file language_check.py
@description 출력 해석(HRN-PARSE-01) — 답에 한자나 다른 나라 글자가 섞였는지 봅니다(CH-01).
@module harness.parsing.language_check

한글, 영문(고유 이름과 코드), 숫자, 기호는 허용합니다. 코드 블록과 코드 표시 안은 보지 않습니다.
사용자가 번역이나 특정 언어를 요청했으면 그 턴에는 점검을 풀어 줍니다.
"""

import re
from collections.abc import Iterable
from enum import StrEnum


class Script(StrEnum):
    """한국어 문장에 섞이면 안 되는 글자의 종류."""

    HAN = "han"
    KANA = "kana"
    CYRILLIC = "cyrillic"
    ARABIC = "arabic"
    HEBREW = "hebrew"
    THAI = "thai"
    DEVANAGARI = "devanagari"


# 글자 종류별 유니코드 범위(끝 포함).
_SCRIPT_RANGES: dict[Script, tuple[tuple[int, int], ...]] = {
    Script.HAN: ((0x3400, 0x4DBF), (0x4E00, 0x9FFF), (0xF900, 0xFAFF), (0x20000, 0x2FA1F)),
    Script.KANA: ((0x3040, 0x30FF), (0x31F0, 0x31FF), (0xFF66, 0xFF9F)),
    Script.CYRILLIC: ((0x0400, 0x052F),),
    Script.ARABIC: ((0x0600, 0x06FF), (0x0750, 0x077F)),
    Script.HEBREW: ((0x0590, 0x05FF),),
    Script.THAI: ((0x0E00, 0x0E7F),),
    Script.DEVANAGARI: ((0x0900, 0x097F),),
}

ALL_SCRIPTS: frozenset[Script] = frozenset(Script)

# 사용자가 다른 언어의 글자를 바랄 때 쓰는 말. 있으면 그 턴의 점검을 풉니다.
_FOREIGN_REQUEST_WORDS = (
    "번역",
    "통역",
    "외국어",
    "원문",
    "한자",
    "한문",
    "일본어",
    "일어로",
    "중국어",
    "러시아어",
    "아랍어",
    "히브리어",
    "태국어",
    "힌디어",
    "translate",
)

_CODE_SPAN = re.compile(r"```.*?(?:```|$)|`[^`\n]*`", re.DOTALL)
_EMPTY_BRACKETS = re.compile(r"\(\s*\)|\[\s*\]|（\s*）")
_DOUBLE_SPACES = re.compile(r"[ \t]{2,}")


def _script_of(character: str) -> Script | None:
    """글자 하나가 섞이면 안 되는 종류인지 봅니다."""
    code = ord(character)
    # 영문, 숫자, 기본 기호는 바로 통과시킵니다.
    if code < 0x0370:
        return None
    for script, ranges in _SCRIPT_RANGES.items():
        if any(start <= code <= end for start, end in ranges):
            return script
    return None


def find_foreign_scripts(text: str) -> frozenset[Script]:
    """
    글에 섞인 다른 나라 글자의 종류를 찾습니다. 코드 블록과 코드 표시 안은 보지 않습니다.

    @param text: 살펴볼 글
    """
    visible = _CODE_SPAN.sub("", text)
    found = {script for script in map(_script_of, visible) if script is not None}
    return frozenset(found)


def allowed_scripts(user_texts: Iterable[str]) -> frozenset[Script]:
    """
    사용자의 말을 보고 이번 턴에 허용할 글자 종류를 정합니다.

    사용자가 그 글자를 직접 썼으면 그 종류를 허용하고, 번역이나 특정 언어를 요청했으면 모두 허용합니다.

    @param user_texts: 이번 말과 바로 앞의 사용자 말 몇 개
    """
    allowed: set[Script] = set()
    for text in user_texts:
        lowered = text.lower()
        if any(word in lowered for word in _FOREIGN_REQUEST_WORDS):
            return ALL_SCRIPTS
        allowed.update(find_foreign_scripts(text))
    return frozenset(allowed)


def is_clean(text: str, allowed: frozenset[Script] = frozenset()) -> bool:
    """
    글에 허용하지 않은 다른 나라 글자가 없는지 봅니다.

    @param text: 살펴볼 글
    @param allowed: 이번 턴에 허용한 글자 종류
    """
    return find_foreign_scripts(text) <= allowed


def strip_foreign(text: str, allowed: frozenset[Script] = frozenset()) -> str:
    """
    허용하지 않은 다른 나라 글자를 글에서 지웁니다. 다시 생성해도 섞여 나올 때의 마지막 수단입니다.

    코드 블록과 코드 표시 안은 그대로 둡니다. 글자를 지워 비게 된 괄호도 함께 지웁니다.

    @param text: 고칠 글
    @param allowed: 이번 턴에 허용한 글자 종류
    """
    result: list[str] = []
    position = 0

    def clean(segment: str) -> str:
        kept = "".join(
            character
            for character in segment
            if (script := _script_of(character)) is None or script in allowed
        )
        kept = _EMPTY_BRACKETS.sub("", kept)
        return _DOUBLE_SPACES.sub(" ", kept)

    # 코드 구간은 건드리지 않고, 그 사이의 글만 고칩니다.
    for match in _CODE_SPAN.finditer(text):
        result.append(clean(text[position : match.start()]))
        result.append(match.group(0))
        position = match.end()
    result.append(clean(text[position:]))
    return "".join(result)
