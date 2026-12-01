"""
@file tokens.py
@description 컨텍스트(HRN-CTX-01) — 글의 토큰 수를 어림하는 계산기입니다.
@module harness.context.tokens

조립할 때마다 엔진에 물으면 느리므로, 예산 계산에는 넉넉하게 잡는 어림값을 씁니다.
엔진이 알려 준 실제 토큰 수가 메시지에 적혀 있으면 조립기가 그 값을 먼저 씁니다.
"""

import math
from typing import Protocol

# 한글 한 글자는 UTF-8로 3바이트입니다. 3바이트를 토큰 하나로 보면 한글은 글자마다 하나,
# 영문은 세 글자마다 하나로 세어, 실제보다 조금 많게 잡힙니다(예산을 넘지 않는 쪽).
_BYTES_PER_TOKEN = 3


class TokenCounter(Protocol):
    """글의 토큰 수를 세는 계산기의 인터페이스."""

    def count(self, text: str) -> int:
        """글의 토큰 수를 내줍니다."""
        ...


class HeuristicTokenCounter:
    """UTF-8 바이트 수로 토큰 수를 어림하는 계산기."""

    def count(self, text: str) -> int:
        """
        글의 토큰 수를 어림합니다.

        @param text: 셀 글
        @returns 넉넉하게 잡은 토큰 수
        """
        if not text:
            return 0
        return math.ceil(len(text.encode("utf-8")) / _BYTES_PER_TOKEN)
