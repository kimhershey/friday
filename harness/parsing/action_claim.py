"""
@file action_claim.py
@description 출력 해석(HRN-PARSE-01) — 답이 도구 없이 일을 했다거나 하겠다고 말하는지 봅니다.
@module harness.parsing.action_claim

작은 모델은 도구를 부르지 않고 "메모장을 열겠습니다", "올렸습니다"처럼 말로만 답하곤 합니다.
턴 실행기는 생각(추론)에서 도구 이름을 찾지 못했을 때, 이 점검으로 도구 실행 단계를 따로 부를지 정합니다.

알아보는 말은 PC나 기기를 다루는 동사의 지난 일(했습니다, 열었어요)과 할 일(열겠습니다, 열게요)입니다.
"열지 못했습니다"처럼 하지 못했다는 말, "답할게요", "설명하겠습니다"처럼 말하는 일을 가리키는 말, "도와드리겠습니다",
긴 설명 속에 지나가듯 나온 말은 셈하지 않습니다.

도구를 쓴 뒤의 답은 `unbacked_texts`로 봅니다. 사용자가 적으라고 준 글을 답은 적었다고 하는데 어느 도구의
인자나 결과에도 그 글이 없으면, 다음 단계를 말로만 하고 멈춘 것입니다.
"""

import re
from collections.abc import Sequence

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
    "적었",
    "썼",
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
    "적겠",
    "쓰겠",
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
    "적을게",
    "쓸게",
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


# 사용자가 적거나 찾으라고 준 글을 가리키는 꼴: 따옴표 안의 글, "가나다라고 써"의 '가나다'.
_QUOTES = "\"'“”‘’"
_QUOTED = re.compile(rf"[{_QUOTES}]([^{_QUOTES}\n]{{1,60}})[{_QUOTES}]")
_SAID_AS = re.compile(rf"(.+)라고[{_QUOTES}.,!?]*")
_HANGUL_FIRST = 0xAC00
_HANGUL_LAST = 0xD7A3
_FINAL_CONSONANT_COUNT = 28
# 이보다 짧은 글('가')은 다른 말에 섞여 나오기 쉬워 견주지 않습니다.
_MIN_TEXT_CHARACTERS = 2


def _has_final_consonant(character: str) -> bool:
    """한글 글자에 받침이 있는지 봅니다. "일이라고"의 '이'처럼 받침 뒤에 붙는 '이'를 떼려고 씁니다."""
    code = ord(character)
    return (
        _HANGUL_FIRST <= code <= _HANGUL_LAST
        and (code - _HANGUL_FIRST) % _FINAL_CONSONANT_COUNT != 0
    )


def _compact(text: str) -> str:
    """빈칸을 모두 뺍니다. "오늘 할 일"과 "오늘할일"을 같은 글로 견주려고 씁니다."""
    return re.sub(r"\s+", "", text)


def requested_texts(request: str) -> tuple[str, ...]:
    """
    사용자의 말에서 적거나 찾으라고 준 글을 뽑습니다. 따옴표 안의 글과 '~(이)라고' 앞의 말입니다.

    "메모장에 가나다라고 써" → '가나다', "할 일이라고 적어" → '할 일'(한 글자면 앞 낱말까지 붙입니다).

    @param request: 사용자의 말
    @returns 뽑은 글. 없으면 빈 튜플
    """
    found = [match.group(1).strip() for match in _QUOTED.finditer(request)]
    words = request.split()
    for index, word in enumerate(words):
        match = _SAID_AS.fullmatch(word)
        if match is None:
            continue
        text = match.group(1)
        # 받침이나 닫는 따옴표 뒤의 '이'는 '이라고'의 것입니다("일이라고", "'안녕'이라고").
        if len(text) >= _MIN_TEXT_CHARACTERS and text.endswith("이"):
            before = text[-2]
            if before in _QUOTES or _has_final_consonant(before):
                text = text[:-1]
        text = text.strip(_QUOTES)
        if len(text) < _MIN_TEXT_CHARACTERS and index > 0:
            text = f"{words[index - 1].strip(_QUOTES)} {text}"
        found.append(text)
    return tuple(
        dict.fromkeys(text for text in found if len(_compact(text)) >= _MIN_TEXT_CHARACTERS)
    )


def unbacked_texts(request: str, answer: str, backing: Sequence[str]) -> tuple[str, ...]:
    """
    답이 다뤘다고 말하는 사용자의 글 가운데, 도구의 인자와 결과 어디에도 없는 글을 고릅니다.

    작은 모델은 메모장을 연 다음 글을 적는 도구를 부르지 않고 "가나다라고 입력했습니다"라고 답하곤 합니다.
    사용자가 준 글('가나다')이 답에는 있는데 이번 턴의 어느 도구도 그 글을 받거나 돌려주지 않았으면,
    말로만 하고 하지 않은 일입니다.

    @param request: 사용자의 말
    @param answer: 모델의 답
    @param backing: 이번 턴의 도구 인자 값과 도구 결과
    @returns 답에만 있는 글. 없으면 빈 튜플
    """
    said = _compact(answer)
    backed = [_compact(text) for text in backing]
    return tuple(
        text
        for text in requested_texts(request)
        if _compact(text) in said and not any(_compact(text) in other for other in backed)
    )


# 낱말 끝에서 떼는 조사. 긴 것부터 맞춥니다.
_WORD_PARTICLES = (
    "에서",
    "으로",
    "이랑",
    "까지",
    "부터",
    "하고",
    "랑",
    "은",
    "는",
    "을",
    "를",
    "의",
    "에",
    "도",
    "로",
    "와",
    "과",
    "만",
    "가",
)
# 쉼표로 늘어놓은 목록을 이루는 낱말은 두 글자 이상이어야 대상으로 봅니다.
_MIN_ITEM_CHARACTERS = 2


def _strip_particle(word: str) -> str:
    """낱말 끝의 조사를 하나 뗍니다. 떼면 한 글자만 남는 낱말은 그대로 둡니다."""
    word = word.strip(_QUOTES + " ")
    for particle in _WORD_PARTICLES:
        if word.endswith(particle) and len(word) > len(particle) + 1:
            return word[: -len(particle)]
    return word


def listed_items(request: str) -> tuple[str, ...]:
    """
    사용자가 쉼표로 늘어놓은 일의 대상을 뽑습니다. 쉼표 앞의 마지막 낱말과 쉼표 뒤의 첫 낱말입니다.

    "메모장, 계산기, 그림판 순서대로 켜줘" → ('메모장', '계산기', '그림판')
    """
    parts = request.split(",")
    if len(parts) < 2:
        return ()
    items: list[str] = []
    for index, part in enumerate(parts):
        words = part.split()
        if not words:
            continue
        ends = []
        if index > 0:
            ends.append(words[0])
        if index < len(parts) - 1:
            ends.append(words[-1])
        for raw in ends:
            item = _strip_particle(raw)
            if len(item) >= _MIN_ITEM_CHARACTERS and item not in items:
                items.append(item)
    return tuple(items)


def unbacked_items(request: str, answer: str, backing: Sequence[str]) -> tuple[str, ...]:
    """
    사용자가 늘어놓은 대상 가운데, 답이 다뤘다고 말하는데 도구 어디에도 없는 것을 고릅니다.

    "메모장, 계산기, 그림판 순서대로 켜줘"에 메모장만 연 뒤 "계산기를 실행했습니다. 이제 그림판을
    실행하겠습니다"라고 하면 ('계산기', '그림판')입니다. 목록의 어느 것도 도구가 다루지 않았으면 아직 일을
    시작하지 않은 것이라 셈하지 않습니다(빈 튜플). 따옴표나 '~라고'로 준 글은 `unbacked_texts`가 봅니다.

    @param request: 사용자의 말
    @param answer: 모델의 답 가운데 일을 했다거나 하겠다는 문장
    @param backing: 이번 턴의 도구 인자 값과 도구 결과
    @returns 답에만 있는 대상. 없으면 빈 튜플
    """
    items = listed_items(request)
    backed = [_compact(text) for text in backing]
    done = [item for item in items if any(_compact(item) in other for other in backed)]
    if not done:
        return ()
    said = _compact(answer)
    return tuple(item for item in items if item not in done and _compact(item) in said)


def reports_action(sentence: str) -> bool:
    """
    문장이 일을 했다고 알리는지 봅니다("메모장을 열었습니다"). 하겠다는 말은 셈하지 않습니다.

    도구를 부르는 응답 안에서 도구를 실행하기도 전에 "작성했습니다"라고 하는 문장을 가릴 때 씁니다.

    @param sentence: 답의 문장 하나
    @returns 짧은 문장에 했다는 말이 있으면 True
    """
    answer = _short(sentence)
    return answer is not None and _PAST.search(answer) is not None
