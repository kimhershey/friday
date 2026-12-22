"""
@file answer_polish.py
@description 출력 해석(HRN-PARSE) — 모델이 쓴 답의 문장을 사용자에게 보이기 전에 다듬습니다.
@module harness.parsing.answer_polish

대화 판은 글을 있는 그대로 보여 주므로(마크다운을 그리지 않음), 마크다운을 쓰지 말라고 일러둬도
섞여 나온 기호(별표, 샵, 역따옴표, 표의 세로줄)를 지워 평문으로 만듭니다. 붙어 나온 두 문장을 떼고,
안쪽 사정인 도구의 영어 이름을 가리고, 답 끝에 버릇처럼 붙는 권유 문장을 가려냅니다.
"""

import re
from collections.abc import Collection

_CODE_FENCE = "```"
# 코드 블록 첫 줄의 언어 이름(```python).
_FENCE_LANGUAGE = re.compile(r"\A[A-Za-z0-9_+#.-]*[ \t]*\n")
_IMAGE = re.compile(r"!\[[^\]]*\]\([^)]*\)")
_LINK = re.compile(r"\[([^\]]+)\]\(([^)\s]*)\)")
# 표의 구분 줄(| --- | --- |). 줄 전체를 지웁니다.
_TABLE_RULE = re.compile(r"^[ \t]*\|?[ \t:|-]*-{3,}[ \t:|-]*(?:\n|$)", re.MULTILINE)
# 표의 한 줄(| 가 | 나 |).
_TABLE_ROW = re.compile(r"^([ \t]*)\|(.+?)\|?[ \t]*$", re.MULTILINE)
_TABLE_BAR = re.compile(r"[ \t]*\|[ \t]*")
_HEADING = re.compile(r"^([ \t]*)#{1,6}[ \t]+", re.MULTILINE)
_QUOTE = re.compile(r"^([ \t]*)>+[ \t]?", re.MULTILINE)
# 별표나 더하기로 적은 목록은 줄표 목록으로 바꿉니다(줄표 목록은 평문으로도 읽힙니다).
_STAR_BULLET = re.compile(r"^([ \t]*)[*+][ \t]+", re.MULTILINE)
_INLINE_CODE = re.compile(r"`([^`\n]*)`")
# 짝이 맞는 강조 표시. 곱하기(2 * 3, 2*3)는 건드리지 않습니다.
_BOLD = re.compile(r"(\*\*\*|\*\*|__)(?=\S)(.+?)(?<=\S)\1")
_ITALIC = re.compile(r"(?<![\w*])\*(?=[^\s*])([^*\n]+?)(?<=[^\s*])\*(?![\w*])")
_STRIKE = re.compile(r"~~(?=\S)(.+?)(?<=\S)~~")
# 문장이 나뉘어 짝을 잃은 굵은 글씨 표시. 숫자나 글자 사이의 것(거듭제곱 2**3)은 남깁니다.
_LONE_BOLD = re.compile(r"(?<![\w)])\*{2,3}|\*{2,3}(?![\w(])")
_LONE_TICK = re.compile(r"`+")

# 띄어쓰기 없이 붙은 두 문장("열겠습니다.열었습니다."). 맺음말 글자 뒤의 마침표 다음에 바로 한글이 올 때만 뗍니다.
_GLUED = re.compile(r"(?<=[다요까죠])([.!?])(?=[가-힣])")

# 답 끝에 버릇처럼 붙는 권유("더 자세한 내용이 필요하시면 요청하십시오.").
_CLOSING_OFFER = re.compile(
    r"\s*[^.?!\n]{0,12}(?:더 자세|자세한|추가|다른 (?:도움|질문|내용|것)|도움이|궁금한)[^.?!\n]{0,30}"
    r"(?:필요하시면|있으시면|원하시면|궁금하시면)[^.?!\n]{0,25}"
    r"(?:요청|말씀|알려|문의|물어|불러)[^.?!\n]{0,15}[.!]?\s*"
)
# 가린 도구 이름 자리에 넣는 말.
_TOOL_STAND_IN = "그 기능"


def unglued(sentence: str) -> list[str]:
    """
    띄어쓰기 없이 붙어 나온 문장을 문장마다 나눕니다. 붙지 않았으면 그대로 하나를 돌려줍니다.

    @param sentence: 분할기가 한 문장으로 본 글
    @returns: 나눈 문장들. 앞 문장 뒤에는 빈칸 하나를 붙입니다.
    """
    if _CODE_FENCE in sentence or _GLUED.search(sentence) is None:
        return [sentence]
    pieces = _GLUED.sub(r"\1\n", sentence).split("\n")
    # 마지막 조각은 원래 끝(빈칸, 줄 바꿈)을 그대로 둡니다.
    return [f"{piece} " for piece in pieces[:-1]] + [pieces[-1]]


def _plain(text: str, *, keeps_blocks: bool = False) -> str:
    """코드 블록 밖의 글에서 마크다운 기호를 지웁니다. `keeps_blocks`면 그림, 링크, 표는 그대로 둡니다."""
    plain = text
    if not keeps_blocks:
        plain = _IMAGE.sub("", plain)
        plain = _LINK.sub(r"\1 (\2)", plain)
        plain = _TABLE_RULE.sub("", plain)
        plain = _TABLE_ROW.sub(lambda row: row.group(1) + _cells(row.group(2)), plain)
    plain = _HEADING.sub(r"\1", plain)
    plain = _QUOTE.sub(r"\1", plain)
    plain = _STAR_BULLET.sub(r"\1- ", plain)
    plain = _INLINE_CODE.sub(r"\1", plain)
    plain = _BOLD.sub(r"\2", plain)
    plain = _STRIKE.sub(r"\1", plain)
    plain = _ITALIC.sub(r"\1", plain)
    plain = _LONE_BOLD.sub("", plain)
    return _LONE_TICK.sub("", plain)


def _cells(row: str) -> str:
    """표 한 줄의 칸을 쉼표로 이어 적습니다."""
    cells = [cell.strip() for cell in _TABLE_BAR.split(row.strip())]
    return ", ".join(cell for cell in cells if cell)


def without_markdown(sentence: str, *, keeps_blocks: bool = False) -> str:
    """
    문장에서 마크다운 기호를 지워 평문으로 만듭니다. 코드 블록 안의 글은 울타리만 떼고 그대로 둡니다.

    말로 한 요청의 답은 `keeps_blocks`로 부릅니다. 코드 블록, 표, 링크, 그림은 소리 내어 읽지 않고
    화면에서 보라고 알리는데(VR-05), 그것을 가리는 쪽이 이 표시를 보고 가리기 때문입니다.

    @param sentence: 답의 문장(코드 블록은 통째로 한 문장입니다)
    @param keeps_blocks: 코드 블록의 울타리, 표, 링크, 그림을 그대로 둘지
    @returns: 평문. 기호뿐이던 문장(표의 구분 줄)은 빈 글
    """
    parts = sentence.split(_CODE_FENCE)
    plain: list[str] = []
    for index, part in enumerate(parts):
        is_code = index % 2 == 1
        if is_code:
            code = part if keeps_blocks else _FENCE_LANGUAGE.sub("", part)
            plain.append(code)
            continue
        plain.append(_plain(part, keeps_blocks=keeps_blocks))
    joiner = _CODE_FENCE if keeps_blocks else ""
    return joiner.join(plain)


def without_tool_names(sentence: str, names: Collection[str]) -> str:
    """
    문장에 그대로 적힌 도구의 영어 이름(get_briefing)을 '그 기능'으로 바꿉니다.

    밑줄이 든 이름만 봅니다. 'clock' 같은 한 낱말 이름은 보통 말과 가릴 수 없습니다.

    @param sentence: 답의 문장
    @param names: 이 턴에 준 도구의 이름
    @returns: 도구 이름을 가린 문장
    """
    listed = sorted((name for name in names if "_" in name), key=len, reverse=True)
    if not listed or not any(name in sentence for name in listed):
        return sentence
    alternatives = "|".join(re.escape(name) for name in listed)
    pattern = re.compile(
        rf"[`'\"‘“]?(?<![A-Za-z0-9_])(?:{alternatives})(?![A-Za-z0-9_])[`'\"’”]?(?:\s*(?:도구|기능|함수))?"
    )
    return pattern.sub(_TOOL_STAND_IN, sentence)


def is_closing_offer(sentence: str) -> bool:
    """
    문장이 답 끝에 버릇처럼 붙는 권유("더 자세한 내용이 필요하시면 요청하십시오.")인지 봅니다.

    @param sentence: 답의 문장
    @returns: 그런 권유뿐인 문장이면 True
    """
    return _CLOSING_OFFER.fullmatch(sentence) is not None
