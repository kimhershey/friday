"""
@file screen_reader.py
@description 실행 루프(HRN-LOOP-02) — 화면을 찍은 그림 한 장을 시각 모델에 보이고, 보이는 것을 글로 받습니다(VI-01).
@module harness.loop.screen_reader

대화와 따로 도는 한 번짜리 호출입니다. 지난 대화는 넣지 않고, 그림과 질문만 보냅니다.
그림은 user 메시지 안에서 글보다 앞에 둡니다.
"""

from contextlib import aclosing

from harness.engines.ports import ChatEngine, ChatRequest, TextDelta
from harness.engines.profile import GenerationDefaults
from harness.messages import ImagePart, system_message, user_message

# 화면에 적힌 글을 그대로 옮기는 일이라 낮은 온도로 답하게 합니다.
_READING_TEMPERATURE = 0.2
_WINDOW_LINE = "[찍은 창] {window}"
_QUESTION_LINE = "[질문] {question}"
_NO_QUESTION = "[할 일] 이 화면에 무엇이 보이는지 설명해 주세요."


class ScreenReader:
    """
    화면 그림을 읽어 주는 호출.

    @param engine: 그림을 받는 추론 엔진
    @param prompt: 화면을 읽는 지시문(조각 `screen_reading`)
    @param max_tokens: 답의 최대 토큰 수
    """

    def __init__(self, *, engine: ChatEngine, prompt: str, max_tokens: int) -> None:
        self._engine = engine
        self._prompt = prompt
        self._max_tokens = max_tokens

    @property
    def can_see(self) -> bool:
        """이 자리의 모델이 그림을 받는지."""
        return self._engine.profile.supports_images

    @property
    def long_side(self) -> int:
        """모델 프로필이 권하는 그림의 긴 변(화소). 정해 두지 않았으면 0."""
        return self._engine.profile.image.recommended_long_side

    async def read(
        self, *, storage_key: str, image_url: str, question: str | None, window: str | None
    ) -> str:
        """
        그림을 보이고 답을 받습니다.

        @param storage_key: 그림의 저장 키
        @param image_url: 엔진에 넘길 그림의 데이터 주소
        @param question: 사용자가 화면에 대해 물은 말. 없으면 화면을 설명하게 합니다.
        @param window: 찍은 창의 제목. 모르면 None
        @returns: 모델의 답. 빈 답이면 빈 글
        @raises EngineError: 엔진이 답하지 못했을 때
        """
        # 1) 그림 뒤에 창의 이름과 질문을 적습니다.
        lines: list[str] = []
        if window:
            lines.append(_WINDOW_LINE.format(window=window))
        asked = question.strip() if question else ""
        lines.append(_QUESTION_LINE.format(question=asked) if asked else _NO_QUESTION)
        message = user_message("\n".join(lines), images=(ImagePart(storage_key=storage_key),))

        # 2) 한 번 부릅니다.
        generation = self._engine.profile.generation.merged_with(
            GenerationDefaults(temperature=_READING_TEMPERATURE, max_tokens=self._max_tokens)
        )
        request = ChatRequest(
            messages=(system_message(self._prompt), message),
            generation=generation,
            image_urls={storage_key: image_url},
        )

        # 3) 답의 글 조각만 모읍니다. 추론 내용은 넣지 않습니다.
        parts: list[str] = []
        async with aclosing(self._engine.stream_chat(request)) as stream:
            async for event in stream:
                if isinstance(event, TextDelta):
                    parts.append(event.text)
        return "".join(parts).strip()
