"""
@file trace_judge.py
@description 채점(HRN-JUDGE-01) — 질문, 단계, 최종 답을 모델에 보여 주고 0에서 1 사이의 점수와 이유를 받습니다(TR-10).
@module harness.judging.trace_judge

방식은 OpenJarvis 1.0.4(Apache-2.0)의 실행 기록 채점(TraceJudge)을 따릅니다. 온도를 0으로 두고
턴 하나를 모델에 보내 점수와 이유를 받습니다. 답의 모양은 OpenJarvis와 달리 JSON 객체 하나로
받아, 읽지 못한 답은 점수가 없는 것으로 넘어갑니다. 엔진이 답하지 못하면 오류를 그대로 올립니다.
"""

import json
import re
from collections.abc import Sequence
from contextlib import aclosing
from dataclasses import dataclass

from harness.engines.ports import ChatEngine, ChatRequest, TextDelta
from harness.engines.profile import GenerationDefaults
from harness.messages import system_message, user_message

# 같은 답에는 같은 점수가 나오도록 온도를 0으로 둡니다.
_JUDGE_TEMPERATURE = 0.0
_JSON_OBJECT_PATTERN = re.compile(r"\{.*\}", re.DOTALL)
# 점수 앞의 빼기 표시와, 10처럼 1보다 큰 수는 받지 않습니다.
_SCORE_PATTERN = re.compile(r"score[^\d\-]{0,5}([01](?:\.\d+)?)(?![\d.])", re.IGNORECASE)

_QUESTION_LABEL = "[사용자의 말]"
_STEPS_LABEL = "[단계]"
_ANSWER_LABEL = "[최종 답]"
_NO_STEPS = "(도구를 쓰지 않음)"
_CUT_MARK = "…"


@dataclass(frozen=True)
class JudgeStep:
    """
    채점 모델에 보여 줄 단계 하나.

    @param title: 한 일의 이름
    @param outcome: 어떻게 끝났는지
    @param summary: 결과의 요약. 없으면 None
    """

    title: str
    outcome: str
    summary: str | None = None


@dataclass(frozen=True)
class JudgeVerdict:
    """
    채점 모델이 내린 판정.

    @param score: 점수(0에서 1)
    @param reason: 점수를 준 이유. 적지 않았으면 빈 글
    """

    score: float
    reason: str


def _as_score(value: object) -> float | None:
    """값을 0에서 1 사이의 점수로 읽습니다. 범위를 벗어나거나 수가 아니면 None입니다."""
    if isinstance(value, bool):
        return None
    if isinstance(value, str):
        try:
            value = float(value.strip())
        except ValueError:
            return None
    if not isinstance(value, int | float):
        return None
    score = float(value)
    if not 0.0 <= score <= 1.0:
        return None
    return score


def parse_verdict(content: str, *, max_reason_characters: int) -> JudgeVerdict | None:
    """
    모델의 답에서 점수와 이유를 읽습니다.

    @param content: 모델의 답
    @param max_reason_characters: 이유의 최대 글자 수
    @returns: 판정. 점수를 읽지 못했으면 None
    """
    # 1) JSON 객체를 먼저 찾습니다. 객체로 읽혔으면 그 안의 점수만 믿습니다.
    match = _JSON_OBJECT_PATTERN.search(content)
    if match is not None:
        try:
            parsed = json.loads(match.group(0))
        except ValueError:
            parsed = None
        if isinstance(parsed, dict):
            score = _as_score(parsed.get("score"))
            if score is None:
                return None
            reason = parsed.get("reason")
            reason_text = reason.strip() if isinstance(reason, str) else ""
            return JudgeVerdict(score=score, reason=reason_text[:max_reason_characters])

    # 2) 작은 모델은 JSON을 틀리기도 합니다. "score: 0.8" 같은 글에서 점수만 읽습니다.
    loose = _SCORE_PATTERN.search(content)
    if loose is None:
        return None
    score = _as_score(loose.group(1))
    if score is None:
        return None
    return JudgeVerdict(score=score, reason="")


def _cut(text: str, max_characters: int) -> str:
    """글이 너무 길면 앞부분만 남깁니다."""
    text = text.strip()
    if len(text) <= max_characters:
        return text
    return text[:max_characters].rstrip() + _CUT_MARK


def _step_line(index: int, step: JudgeStep, max_characters: int) -> str:
    """단계 하나를 한 줄로 적습니다."""
    line = f"{index}. {step.title} ({step.outcome})"
    if step.summary is not None and step.summary.strip():
        line += f": {_cut(step.summary, max_characters)}"
    return line


class TraceJudge:
    """
    턴 하나의 답에 점수를 매기는 채점기.

    @param engine: 채점에 쓸 추론 엔진
    @param prompt: 채점 지시문(조각 `trace_judge`)
    @param max_tokens: 답의 최대 토큰 수
    @param max_text_characters: 질문과 최종 답을 보여 줄 때의 최대 글자 수
    @param max_step_characters: 단계 하나의 결과를 보여 줄 때의 최대 글자 수
    @param max_reason_characters: 이유의 최대 글자 수
    """

    def __init__(
        self,
        *,
        engine: ChatEngine,
        prompt: str,
        max_tokens: int,
        max_text_characters: int = 4000,
        max_step_characters: int = 400,
        max_reason_characters: int = 300,
    ) -> None:
        self._engine = engine
        self._prompt = prompt
        self._max_tokens = max_tokens
        self._max_text_characters = max_text_characters
        self._max_step_characters = max_step_characters
        self._max_reason_characters = max_reason_characters

    async def judge(
        self, *, question: str, steps: Sequence[JudgeStep], answer: str
    ) -> JudgeVerdict | None:
        """
        답 하나를 채점합니다.

        @param question: 사용자가 한 말
        @param steps: 프라이데이가 거친 단계(도구로 한 일)
        @param answer: 최종 답
        @returns: 판정. 모델의 답에서 점수를 읽지 못했으면 None
        @raises EngineError 추론 엔진이 답하지 못했을 때
        """
        generation = self._engine.profile.generation.merged_with(
            GenerationDefaults(temperature=_JUDGE_TEMPERATURE, max_tokens=self._max_tokens)
        )
        request = ChatRequest(
            messages=(
                system_message(self._prompt),
                user_message(self._material(question, steps, answer)),
            ),
            generation=generation,
        )

        parts: list[str] = []
        async with aclosing(self._engine.stream_chat(request)) as stream:
            async for event in stream:
                if isinstance(event, TextDelta):
                    parts.append(event.text)

        return parse_verdict("".join(parts), max_reason_characters=self._max_reason_characters)

    def _material(self, question: str, steps: Sequence[JudgeStep], answer: str) -> str:
        """채점할 자료를 한 덩어리의 글로 만듭니다."""
        step_lines = [
            _step_line(index, step, self._max_step_characters)
            for index, step in enumerate(steps, start=1)
        ]
        if not step_lines:
            step_lines = [_NO_STEPS]
        return "\n".join(
            [
                _QUESTION_LABEL,
                _cut(question, self._max_text_characters),
                "",
                _STEPS_LABEL,
                *step_lines,
                "",
                _ANSWER_LABEL,
                _cut(answer, self._max_text_characters),
            ]
        )
