"""
@file spoken_summary.py
@description 컨텍스트(HRN-CTX) — 글로 쓴 긴 답을, 소리 내어 들려줄 짧은 말로 모델에게 한 번 더 줄이게 합니다.
@module harness.context.spoken_summary

긴 답을 끝까지 읽으면 음성 대답이 너무 오래 걸립니다. 답 전체는 화면에 그대로 두고, 말로는
이 요약만 들려줍니다. 얼마나 긴 답부터 줄일지는 부르는 쪽(음성 서비스)이 정합니다.
"""

from contextlib import aclosing

from harness.engines.errors import EngineError
from harness.engines.ports import ChatEngine, ChatRequest, TextDelta
from harness.engines.profile import GenerationDefaults
from harness.messages import system_message, user_message
from harness.parsing.language_check import allowed_scripts, strip_foreign

_QUESTION_TITLE = "## 사용자의 말"
_NO_QUESTION = "(없음)"
_ANSWER_TITLE = "## 글로 쓴 답"

# 요약은 지어내지 않아야 하므로 낮은 온도로 만듭니다.
_SUMMARY_TEMPERATURE = 0.2


class SpokenSummarizer:
    """
    글로 쓴 답을 말로 들려줄 요약으로 줄이는 요약기.

    @param engine: 요약에 쓸 추론 엔진
    @param prompt: 요약 지시문(조각 `spoken_summary`)
    @param max_tokens: 요약의 최대 토큰 수
    @param max_answer_characters: 모델에 넘기는 답의 최대 글자 수. 넘는 뒷부분은 넘기지 않습니다.
    """

    def __init__(
        self, *, engine: ChatEngine, prompt: str, max_tokens: int, max_answer_characters: int
    ) -> None:
        self._engine = engine
        self._prompt = prompt
        self._max_tokens = max_tokens
        self._max_answer_characters = max_answer_characters

    async def summarize(self, question: str, answer: str) -> str | None:
        """
        글로 쓴 답을 소리 내어 들려줄 짧은 말로 줄입니다.

        @param question: 그 답을 부른 사용자의 말. 모르면 빈 글
        @param answer: 글로 쓴 답 전체
        @returns 줄인 말. 줄일 답이 없거나 엔진이 실패했거나 빈 답이면 None
        """
        material = answer.strip()[: self._max_answer_characters]
        if not material:
            return None

        # 1) 사용자의 말과 답을 한 메시지에 담아 보냅니다.
        body = "\n\n".join(
            [
                f"{_QUESTION_TITLE}\n{question.strip() or _NO_QUESTION}",
                f"{_ANSWER_TITLE}\n{material}",
            ]
        )
        generation = self._engine.profile.generation.merged_with(
            GenerationDefaults(temperature=_SUMMARY_TEMPERATURE, max_tokens=self._max_tokens)
        )
        request = ChatRequest(
            messages=(system_message(self._prompt), user_message(body)), generation=generation
        )

        # 2) 답의 글 조각만 모읍니다. 추론 내용은 요약에 넣지 않습니다.
        parts: list[str] = []
        try:
            async with aclosing(self._engine.stream_chat(request)) as stream:
                async for event in stream:
                    if isinstance(event, TextDelta):
                        parts.append(event.text)
        except EngineError:
            return None

        # 3) 사용자의 말과 답에 없던 다른 나라 글자가 섞였으면 지웁니다(CH-01).
        allowed = allowed_scripts((question, material))
        summary = strip_foreign("".join(parts), allowed).strip()
        return summary or None
