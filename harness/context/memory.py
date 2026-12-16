"""
@file memory.py
@description 컨텍스트(HRN-CTX-03) — 대화에서 오래 기억할 사실을 뽑고, 기억한 사실을 모델에 보낼 글로 만듭니다.
@module harness.context.memory

방식은 OpenJarvis 1.0.4(Apache-2.0)의 기억 모듈을 따릅니다(memory/extractor.py,
tools/storage/context.py). 턴 하나를 모델에 보내 JSON 배열로 사실을 받고, 실패하면 사실이 없는
것으로 넘어갑니다. 배열이 아닌 답은 OpenJarvis와 달리 목록 표시가 붙은 줄만 받습니다. 기억한 사실은 관련도 검색 없이 최신 것부터 예산 안에서 모두 붙입니다.
"""

import json
import re
from collections.abc import Sequence
from contextlib import aclosing

from harness.context.tokens import TokenCounter
from harness.engines.errors import EngineError
from harness.engines.ports import ChatEngine, ChatRequest, TextDelta
from harness.engines.profile import GenerationDefaults
from harness.messages import system_message, user_message

_USER_LABEL = "사용자"
_ASSISTANT_LABEL = "프라이데이"
_FACT_PREFIX = "- "

# 모델이 사실이 없다는 뜻으로 적곤 하는 글. 사실로 저장하지 않습니다.
_NON_FACTS = frozenset({"[]", "none", "n/a", "null", "없음"})
# 이번 대화에서 사용자가 한 일(무엇을 시키거나 물은 것)을 적은 글. 지시문이 뽑지 말라고 해도 작은 모델은
# "사용자는 회의 알림 설정을 요청했다", "사용자가 AI의 이름을 물어보았다"처럼 적곤 합니다. 오래 기억할
# 사실이 아니므로 버립니다. 선호를 적은 "결론부터 듣기를 원한다" 같은 글은 남깁니다.
_REQUEST_ACT_PATTERN = re.compile(
    r"(?:요청|문의|질문|부탁|지시)(?:을\s*)?(?:했|하였|함)"
    r"|물어(?:보았|봤|보았습니|봤습니)|물었|상호\s*작용"
)
# 뽑을 사실이 없다는 말이나 대화 자체를 두고 한 말("기억할 만한 이전 대화 내용이 없습니다").
_META_PATTERN = re.compile(r"기억할|대화 내용|이전 대화|사실이 없|정보가 없")
# 이번 대화 때만 맞는 글. "사용자는 오늘 기분이 우울하다", "모레 오후 3시에 치과 알림을 설정해야 한다"처럼
# 오늘·내일 같은 말로 그날에 묶인 글은 며칠 뒤에 읽으면 틀린 말이 되므로 버립니다.
_TRANSIENT_PATTERN = re.compile(
    r"(?<![가-힣])(?:오늘|내일|모레|어제|그저께|방금|아까)(?:[은는에도의]|\s|$)"
)
_JSON_ARRAY_PATTERN = re.compile(r"\[.*\]", re.DOTALL)
_LIST_MARKER_PATTERN = re.compile(r"^\s*(?:[-*•]|\d+[.)])\s+")
_QUOTES = "\"'"

# 사실은 대화에 있는 것만 뽑아야 하므로 온도를 0으로 둡니다.
_EXTRACTION_TEMPERATURE = 0.0


def _coerce_to_list(content: str) -> list[str]:
    """모델의 답을 글의 목록으로 바꿉니다. JSON 배열을 먼저 찾고, 없으면 줄 단위로 읽습니다."""
    match = _JSON_ARRAY_PATTERN.search(content)
    if match is not None:
        try:
            parsed = json.loads(match.group(0))
        except ValueError:
            parsed = None
        if isinstance(parsed, list):
            return [str(item) for item in parsed]

    # 작은 모델은 목록으로 한 줄에 사실 하나씩 적기도 합니다. 목록 표시가 붙은 줄만 받습니다.
    # 표시 없는 줄("기억할 것이 없습니다" 같은 설명)은 사실이 아닐 수 있어 버립니다.
    items: list[str] = []
    for line in content.splitlines():
        stripped = line.strip()
        if _LIST_MARKER_PATTERN.match(stripped) is not None:
            items.append(_LIST_MARKER_PATTERN.sub("", stripped))
    return items


def parse_facts(content: str, *, max_facts: int, max_characters: int) -> list[str]:
    """
    모델의 답에서 사실을 읽어, 겹치는 것을 빼고 건수와 길이를 맞춥니다.

    @param content: 모델의 답
    @param max_facts: 한 턴에서 받을 사실의 최대 건수
    @param max_characters: 사실 하나의 최대 글자 수
    """
    facts: list[str] = []
    seen: set[str] = set()
    for item in _coerce_to_list(content):
        fact = item.strip().strip(_QUOTES).strip()
        if not fact or fact.lower() in _NON_FACTS:
            continue
        if _REQUEST_ACT_PATTERN.search(fact) is not None:
            continue
        if _TRANSIENT_PATTERN.search(fact) is not None:
            continue
        if _META_PATTERN.search(fact) is not None:
            continue
        fact = fact[:max_characters].rstrip()
        key = fact.lower()
        if key in seen:
            continue
        seen.add(key)
        facts.append(fact)
        if len(facts) >= max_facts:
            break
    return facts


class FactExtractor:
    """
    턴 하나에서 오래 기억할 사실을 뽑는 추출기.

    @param engine: 추출에 쓸 추론 엔진
    @param prompt: 추출 지시문(조각 `fact_extraction`)
    @param max_facts: 한 턴에서 받을 사실의 최대 건수
    @param max_characters: 사실 하나의 최대 글자 수
    @param max_tokens: 답의 최대 토큰 수
    """

    def __init__(
        self,
        *,
        engine: ChatEngine,
        prompt: str,
        max_facts: int,
        max_characters: int,
        max_tokens: int,
    ) -> None:
        self._engine = engine
        self._prompt = prompt
        self._max_facts = max_facts
        self._max_characters = max_characters
        self._max_tokens = max_tokens

    async def extract(self, user_text: str, assistant_text: str = "") -> list[str]:
        """
        사용자의 말과 그 답에서 사실을 뽑습니다. 실패하면 빈 목록을 돌려주고 예외를 내지 않습니다.

        @param user_text: 사용자의 말(블록을 뺀 글)
        @param assistant_text: 그 답
        """
        user_text = user_text.strip()
        if not user_text:
            return []

        exchange = f"{_USER_LABEL}: {user_text}"
        if assistant_text.strip():
            exchange += f"\n{_ASSISTANT_LABEL}: {assistant_text.strip()}"

        generation = self._engine.profile.generation.merged_with(
            GenerationDefaults(temperature=_EXTRACTION_TEMPERATURE, max_tokens=self._max_tokens)
        )
        request = ChatRequest(
            messages=(system_message(self._prompt), user_message(exchange)), generation=generation
        )

        parts: list[str] = []
        try:
            async with aclosing(self._engine.stream_chat(request)) as stream:
                async for event in stream:
                    if isinstance(event, TextDelta):
                        parts.append(event.text)
        except EngineError:
            return []

        return parse_facts(
            "".join(parts), max_facts=self._max_facts, max_characters=self._max_characters
        )


def format_facts(facts: Sequence[str], *, counter: TokenCounter, max_tokens: int) -> str | None:
    """
    기억한 사실을 모델에 보낼 글로 만듭니다. 앞에 온 것(최신)부터 예산 안에서 담습니다.

    @param facts: 기억한 사실(최신 것부터). 대답에 써도 되는 것만 넘깁니다.
    @param counter: 토큰 수를 세는 도구
    @param max_tokens: 기억에 쓸 토큰 예산
    @returns "- 사실" 줄을 이은 글. 담을 것이 없으면 None
    """
    lines: list[str] = []
    used_tokens = 0
    for fact in facts:
        line = f"{_FACT_PREFIX}{fact}"
        cost = counter.count(line)
        # 예산을 넘는 사실은 건너뛰고, 더 짧은 다음 사실을 봅니다.
        if used_tokens + cost > max_tokens:
            continue
        lines.append(line)
        used_tokens += cost
    return "\n".join(lines) if lines else None
