"""
@file sentence_splitter.py
@description 출력 해석(HRN-PARSE-02) — 조각으로 오는 답을 문장 단위로 자릅니다.
@module harness.parsing.sentence_splitter

문장이 완성될 때마다 한국어 점검과 음성 합성으로 넘기기 위한 것입니다. 잘라 낸 조각을
이어 붙이면 원래 글과 똑같아야 하므로, 문장 뒤의 빈칸과 줄 바꿈도 조각에 그대로 둡니다.
코드 블록 안에서는 자르지 않습니다.
"""

import re

# 문장 끝: 마침표·물음표·느낌표(숫자 바로 뒤의 마침표는 목록 번호나 소수일 수 있어 제외),
# 닫는 따옴표나 괄호, 그리고 빈칸. 또는 줄 바꿈.
_BOUNDARY = re.compile(r"(?<![0-9])[.!?…。！？]+[\"')\]}”’」』]*\s+|\n+")
_CODE_FENCE = "```"


class SentenceSplitter:
    """조각으로 오는 글을 문장 단위로 자르는 분할기."""

    def __init__(self) -> None:
        self._buffer = ""

    def _inside_code_block(self, end: int) -> bool:
        """버퍼의 `end`까지에 닫히지 않은 코드 블록이 있는지 봅니다."""
        return self._buffer.count(_CODE_FENCE, 0, end) % 2 == 1

    def feed(self, text: str) -> list[str]:
        """
        글 조각을 받아, 완성된 문장들을 내줍니다.

        문장 끝 뒤에 다음 글자가 와야 문장이 끝났다고 보므로, 마지막 문장은
        다음 조각이 오거나 `flush`를 부를 때 나옵니다.

        @param text: 엔진이 준 글 조각
        """
        self._buffer += text
        sentences: list[str] = []
        search_from = 0

        while True:
            match = _BOUNDARY.search(self._buffer, search_from)
            if match is None:
                return sentences

            # 버퍼의 끝에 닿은 경계는 아직 이어질 수 있어 기다립니다(예: "3." 뒤에 "5"가 올 때).
            if match.end() >= len(self._buffer):
                return sentences

            # 코드 블록 안의 경계는 건너뜁니다.
            if self._inside_code_block(match.end()):
                search_from = match.end()
                continue

            sentences.append(self._buffer[: match.end()])
            self._buffer = self._buffer[match.end() :]
            search_from = 0

    def flush(self) -> list[str]:
        """스트림이 끝났을 때 남은 글을 마지막 문장으로 내줍니다."""
        rest = self._buffer
        self._buffer = ""
        if not rest:
            return []
        return [rest]


def split_sentences(text: str) -> list[str]:
    """
    글 전체를 문장으로 자릅니다. 빈칸만 있는 조각은 뺍니다.

    @param text: 자를 글
    @returns 앞뒤 빈칸을 다듬은 문장 목록
    """
    splitter = SentenceSplitter()
    pieces = [*splitter.feed(text), *splitter.flush()]
    return [piece.strip() for piece in pieces if piece.strip()]
