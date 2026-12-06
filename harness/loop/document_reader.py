"""
@file document_reader.py
@description 실행 루프(HRN-LOOP-02) — 문서의 한 쪽을 그린 그림을 시각 모델에 보이고, 적힌 글을 그대로 옮겨 받습니다(VI-03).
@module harness.loop.document_reader

대화와 따로 도는 한 번짜리 호출입니다. 지난 대화는 넣지 않고, 그림 한 장과 할 일만 보냅니다.
그림은 user 메시지 안에서 글보다 앞에 둡니다.
"""

from contextlib import aclosing

from harness.engines.ports import ChatEngine, ChatRequest, TextDelta
from harness.engines.profile import GenerationDefaults
from harness.messages import ImagePart, system_message, user_message

# 적힌 글을 한 글자도 바꾸지 않고 옮기는 일이라 가장 낮은 온도로 답하게 합니다.
_READING_TEMPERATURE = 0.0
_FILE_LINE = "[파일] {name} ({page}/{page_count}쪽)"
_QUESTION_LINE = "[질문] {question}"
_NO_QUESTION = "[할 일] 이 쪽에 적힌 글을 그대로 옮겨 적어 주세요."


class DocumentReader:
    """
    문서의 한 쪽을 그린 그림에서 글을 옮겨 적는 호출.

    @param engine: 그림을 받는 추론 엔진
    @param prompt: 문서를 읽는 지시문(조각 `document_reading`)
    @param max_tokens: 한 쪽을 옮겨 적은 답의 최대 토큰 수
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
        self,
        *,
        storage_key: str,
        image_url: str,
        name: str,
        page: int,
        page_count: int,
        question: str | None,
    ) -> str:
        """
        한 쪽의 그림을 보이고, 옮겨 적은 글을 받습니다.

        @param storage_key: 그림을 가리키는 키(메시지의 그림 조각과 그림의 주소를 잇는 이름)
        @param image_url: 엔진에 넘길 그림의 데이터 주소
        @param name: 파일의 이름
        @param page: 이 그림의 쪽(1부터)
        @param page_count: 전체 쪽수
        @param question: 사용자가 이 파일에 대해 물은 말. 없으면 옮겨 적기만 합니다.
        @returns: 모델이 옮겨 적은 글. 빈 답이면 빈 글
        @raises EngineError: 엔진이 답하지 못했을 때
        """
        # 1) 그림 뒤에 어느 파일의 몇 쪽인지와 할 일을 적습니다.
        asked = question.strip() if question else ""
        lines = [
            _FILE_LINE.format(name=name, page=page, page_count=page_count),
            _QUESTION_LINE.format(question=asked) if asked else _NO_QUESTION,
        ]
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
