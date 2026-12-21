"""
@file speech_text.py
@description 출력 해석(HRN-PARSE) — 답의 문장을 소리 내어 읽을 글로 다듬고, 읽지 않아 눈으로 봐야 할 내용이 있는지 가립니다(VR-05).
@module harness.parsing.speech_text

음성 답에는 꾸밈을 쓰지 말라고 모델에 일러두지만, 그래도 섞여 나온 마크다운 기호와
인터넷 주소, 코드, 그림 문자(이모지)는 읽지 않게 걸러 냅니다. 화면에는 원래 글이 그대로 보입니다.
"""

import re

_CODE_BLOCK = re.compile(r"```.*?(?:```|\Z)", re.DOTALL)
_INLINE_CODE = re.compile(r"`([^`\n]*)`")
_IMAGE = re.compile(r"!\[[^\]]*\]\([^)]*\)")
_LINK = re.compile(r"\[([^\]]+)\]\([^)]*\)")
_URL = re.compile(r"(?:https?://|www\.)\S+", re.IGNORECASE)
# 줄 머리의 제목 표시(#), 인용 표시(>), 목록 표시(-, *, +).
_LINE_MARKER = re.compile(r"^[ \t]*(?:#{1,6}|>+|[-*+])[ \t]+", re.MULTILINE)
# 표의 구분 줄(| --- | --- |).
_TABLE_RULE = re.compile(r"^[ \t]*\|?[ \t:|-]*-{3,}[ \t:|-]*$", re.MULTILINE)
# 강조 표시. 빈칸 사이에 홀로 있는 별표(곱하기)는 남깁니다.
_EMPHASIS = re.compile(r"(?<!\s)\*{1,3}|\*{1,3}(?!\s)|_{2,3}|~~")
_TABLE_BAR = re.compile(r"[ \t]*\|[ \t]*")
# 그림 문자(이모지)와 그것을 잇거나 꾸미는 부호. 음성 합성이 엉뚱하게 읽거나 멈칫하므로 읽지 않습니다.
# 그림 문자 구역, 기호·딩벳 구역(☀ ✔ 등), 국기, 살색 꾸밈, 이음 부호(ZWJ), 그림꼴 지정 부호를 덮습니다.
_EMOJI = re.compile(
    "[\U0001F000-\U0001FAFF\u2600-\u27BF\u2B00-\u2BFF\uFE0E\uFE0F\u200D\u20E3]+"
)
_SPACES = re.compile(r"\s+")
# 목록의 한 줄(-, *, +, 1., 1)).
_LIST_ITEM = re.compile(r"^[ \t]*(?:[-*+]|\d+[.)])[ \t]+\S", re.MULTILINE)
# 이만큼부터는 긴 목록으로 봅니다. 말로는 개수와 앞의 몇 개만 전하므로 나머지는 화면에서 봅니다.
LONG_LIST_ITEMS = 4
# 읽을 글자가 하나라도 있는지(한글, 영문자, 숫자).
_READABLE = re.compile(r"[0-9A-Za-z가-힣]")


def speakable_text(text: str) -> str:
    """
    문장을 소리 내어 읽을 글로 바꿉니다.

    @param text: 답의 문장 하나(마크다운이 섞여 있을 수 있음)
    @returns: 읽을 글. 읽을 것이 없으면(코드, 주소, 기호뿐이면) 빈 글
    """
    # 1) 읽지 않는 것(코드 블록, 그림, 주소)을 덜어 냅니다.
    spoken = _CODE_BLOCK.sub(" ", text)
    spoken = _IMAGE.sub(" ", spoken)
    spoken = _LINK.sub(r"\1", spoken)
    spoken = _URL.sub(" ", spoken)

    # 2) 꾸밈 기호를 지우고 글만 남깁니다.
    spoken = _TABLE_RULE.sub(" ", spoken)
    spoken = _LINE_MARKER.sub("", spoken)
    spoken = _INLINE_CODE.sub(r"\1", spoken)
    spoken = _EMPHASIS.sub("", spoken)
    spoken = _TABLE_BAR.sub(" ", spoken)
    spoken = _EMOJI.sub("", spoken)

    # 3) 빈칸을 하나로 줄입니다. 읽을 글자가 없으면 소리 내지 않습니다.
    spoken = _SPACES.sub(" ", spoken).strip()
    if _READABLE.search(spoken) is None:
        return ""
    return spoken


def has_visual_content(text: str) -> bool:
    """
    답에 소리 내어 읽지 않아 눈으로 봐야 할 내용이 있는지 봅니다(VR-05, UI-12).

    코드 블록, 표, 그림, 인터넷 주소, 긴 목록이 그런 내용입니다.

    @param text: 답 전체의 글(마크다운이 섞여 있을 수 있음)
    @returns: 그런 내용이 하나라도 있으면 True
    """
    # 1) 읽을 때 통째로 덜어 내는 것.
    patterns = (_CODE_BLOCK, _IMAGE, _LINK, _URL)
    if any(pattern.search(text) is not None for pattern in patterns):
        return True
    # 2) 표. 구분 줄에 세로줄이 있어야 표입니다(세로줄이 없으면 가로줄일 뿐입니다).
    if any("|" in rule.group() for rule in _TABLE_RULE.finditer(text)):
        return True
    # 3) 긴 목록.
    return len(_LIST_ITEM.findall(text)) >= LONG_LIST_ITEMS
