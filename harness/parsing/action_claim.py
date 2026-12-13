"""
@file action_claim.py
@description 출력 해석(HRN-PARSE-01) — 답이 도구 없이 일을 했다거나 하겠다고 말하는지 봅니다.
@module harness.parsing.action_claim

작은 모델은 도구를 부르지 않고 "메모장을 열겠습니다", "올렸습니다"처럼 말로만 답하곤 합니다.
턴 실행기는 생각(추론)에서 도구 이름을 찾지 못했을 때, 이 점검으로 도구 실행 단계를 따로 부를지 정합니다.

알아보는 말은 PC나 기기를 다루는 동사의 지난 일(했습니다, 열었어요)과 할 일(열겠습니다, 열게요)입니다.
"열지 못했습니다"처럼 하지 못했다는 말, "답할게요", "설명하겠습니다"처럼 말하는 일을 가리키는 말, "도와드리겠습니다",
긴 설명 속에 지나가듯 나온 말은 셈하지 않습니다.
"""

import re

# 이보다 긴 답은 설명으로 보고 점검하지 않습니다. 말로만 한 답은 대개 한두 문장입니다.
MAX_CLAIM_CHARACTERS = 120

# 일을 한다는 동사의 줄기. 지난 일, 할 일, "~ㄹ게요"의 꼴을 모두 적습니다.
# "해 드렸습니다", "열어 드릴게요"처럼 돕는 말이 붙은 꼴은 '드리다'의 꼴이 맡습니다.
_PAST_STEMS = (
    "했",
    "하였",
    "됐",
    "되었",
    "열었",
    "닫았",
    "켰",
    "껐",
    "올렸",
    "내렸",
    "옮겼",
    "바꿨",
    "바꾸었",
    "맞췄",
    "줄였",
    "높였",
    "낮췄",
    "띄웠",
    "눌렀",
    "보냈",
    "만들었",
    "찾았",
    "멈췄",
    "틀었",
    "넣었",
    "지웠",
    "움직였",
    "드렸",
    "두었",
    "뒀",
    "놓았",
    "놨",
)
_FUTURE_STEMS = (
    "하겠",
    "열겠",
    "닫겠",
    "켜겠",
    "끄겠",
    "올리겠",
    "내리겠",
    "옮기겠",
    "바꾸겠",
    "맞추겠",
    "줄이겠",
    "높이겠",
    "낮추겠",
    "띄우겠",
    "누르겠",
    "보내겠",
    "만들겠",
    "찾겠",
    "멈추겠",
    "틀겠",
    "넣겠",
    "지우겠",
    "움직이겠",
    "드리겠",
    "두겠",
    "놓겠",
    "보겠",
)
_PROMISE_STEMS = (
    "할게",
    "열게",
    "닫을게",
    "켤게",
    "끌게",
    "올릴게",
    "내릴게",
    "옮길게",
    "바꿀게",
    "맞출게",
    "줄일게",
    "높일게",
    "낮출게",
    "띄울게",
    "누를게",
    "보낼게",
    "만들게",
    "찾을게",
    "멈출게",
    "틀게",
    "넣을게",
    "지울게",
    "움직일게",
    "드릴게",
    "둘게",
    "놓을게",
    "볼게",
)


def _alternatives(stems: tuple[str, ...]) -> str:
    """줄기들을 정규식의 고르기로 묶습니다. 긴 것을 먼저 맞춰 보게 합니다."""
    return "|".join(sorted(stems, key=len, reverse=True))


# 바로 앞에 붙으면 일을 한다는 말이 아닌 것: 하지 못했다는 말, 말하는 일, "도와드리겠습니다" 같은 인사말.
_NOT_ACTION_PREFIXES = ("못", "답", "말", "설명", "말씀", "도와")

_PREFIX_GUARD = "".join(f"(?<!{prefix})" for prefix in _NOT_ACTION_PREFIXES)
# 줄기 뒤에 맺음말이 오고 문장이 끝나야 합니다.
_SENTENCE_END = r"(?=[\s.!~,]|$)"
_PAST = re.compile(
    rf"{_PREFIX_GUARD}(?:{_alternatives(_PAST_STEMS)})(?:습니다|어요){_SENTENCE_END}"
)
_PROMISE = re.compile(
    rf"{_PREFIX_GUARD}(?:(?:{_alternatives(_FUTURE_STEMS)})(?:습니다|어요)"
    rf"|(?:{_alternatives(_PROMISE_STEMS)})요){_SENTENCE_END}"
)


def _short(text: str) -> str | None:
    """점검할 만한 짧은 답이면 앞뒤 빈칸을 뗀 글을, 아니면 None을 내줍니다."""
    answer = text.strip()
    if not answer or len(answer) > MAX_CLAIM_CHARACTERS:
        return None
    return answer


def claims_action(text: str) -> bool:
    """
    답이 일을 했다거나 하겠다고 말하는지 봅니다.

    @param text: 모델의 답
    @returns 짧은 답에 일을 했다거나 하겠다는 말이 있으면 True
    """
    answer = _short(text)
    return answer is not None and (_PAST.search(answer) or _PROMISE.search(answer)) is not None


def promises_action(text: str) -> bool:
    """
    답이 앞으로 일을 하겠다고 말하는지 봅니다("누르겠습니다", "열게요"). 한 일을 알리는 말은 셈하지 않습니다.

    도구를 이미 쓴 뒤의 답에서 다음 단계를 말로만 하고 멈췄는지 가릴 때 씁니다. "검색했습니다"처럼
    끝난 일을 알리는 말까지 셈하면, 다 끝난 뒤에도 도구를 또 부르게 됩니다.

    @param text: 모델의 답
    @returns 짧은 답에 하겠다는 말이 있으면 True
    """
    answer = _short(text)
    return answer is not None and _PROMISE.search(answer) is not None
