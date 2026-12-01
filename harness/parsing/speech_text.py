"""
@file speech_text.py
@description 출력 해석(HRN-PARSE) — 답의 문장을 소리 내어 읽을 글로 다듬습니다(VR-05).
@module harness.parsing.speech_text

음성 답에는 꾸밈을 쓰지 말라고 모델에 일러두지만, 그래도 섞여 나온 마크다운 기호와
인터넷 주소, 코드는 읽지 않게 걸러 냅니다. 화면에는 원래 글이 그대로 보입니다.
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
_SPACES = re.compile(r"\s+")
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

    # 3) 빈칸을 하나로 줄입니다. 읽을 글자가 없으면 소리 내지 않습니다.
    spoken = _SPACES.sub(" ", spoken).strip()
    if _READABLE.search(spoken) is None:
        return ""
    return spoken
