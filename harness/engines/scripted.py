"""
@file scripted.py
@description 엔진 어댑터(HRN-ENG) — 미리 적어 둔 답을 내주는 시험용 엔진입니다.
@module harness.engines.scripted

추론 서버 없이 턴 실행기와 평가 하네스를 돌려 볼 때 씁니다. 받은 요청을 모아 두어,
테스트가 모델에 무엇을 보냈는지 확인할 수 있습니다.
"""

from collections.abc import AsyncGenerator, Sequence

from harness.engines.ports import ChatRequest, EngineEvent, Finished, FinishReason, TextDelta
from harness.engines.profile import ModelProfile

Script = Sequence[EngineEvent] | Exception


def text_script(*chunks: str) -> list[EngineEvent]:
    """
    글 조각들을 답 하나의 대본으로 만듭니다.

    @param chunks: 차례로 내줄 글 조각
    """
    events: list[EngineEvent] = [TextDelta(chunk) for chunk in chunks]
    events.append(Finished(reason=FinishReason.STOP))
    return events


class ScriptedEngine:
    """
    대본대로 답하는 엔진. 호출마다 대본을 하나씩 씁니다.

    @param profile: 흉내 낼 모델의 프로필
    @param scripts: 호출 순서대로의 대본. 예외를 넣으면 그 호출에서 예외를 냅니다.
    """

    def __init__(self, profile: ModelProfile, scripts: Sequence[Script]) -> None:
        self._profile = profile
        self._scripts = list(scripts)
        self.requests: list[ChatRequest] = []

    @property
    def profile(self) -> ModelProfile:
        """흉내 내는 모델의 프로필."""
        return self._profile

    async def stream_chat(self, request: ChatRequest) -> AsyncGenerator[EngineEvent]:
        """다음 대본의 조각을 차례로 내줍니다."""
        self.requests.append(request)
        if not self._scripts:
            raise AssertionError("대본보다 많은 호출이 왔습니다")

        script = self._scripts.pop(0)
        if isinstance(script, Exception):
            raise script
        for event in script:
            yield event

    async def count_tokens(self, text: str) -> int | None:
        """토큰을 세지 않습니다."""
        return None

    async def is_ready(self) -> bool:
        """언제나 준비되어 있습니다."""
        return True
