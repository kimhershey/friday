"""
@file feedback_tools.py
@description 내장 도구(SVC-BLT) — 방금 한 답을 좋음이나 나쁨으로 평가해 두는 도구입니다(TR-08).
@module backend.app.tools.feedback_tools

"방금 답 좋았어" 같은 말 한마디로 평가를 남깁니다. 가벼운 변경(1등급)이어서, 이 턴에서 밖의 글을
읽은 뒤에 부르면 게이트웨이가 승인을 받습니다(TR-09). 답을 고쳐 쓰는 일은 화면에서만 합니다.
"""

from typing import Any

from backend.app.core.errors import ApiError
from backend.app.schemas.feedback import FeedbackBody
from backend.app.services.feedback_service import FeedbackService
from backend.app.tools.base import (
    ActionSummary,
    Tool,
    ToolContext,
    ToolError,
    ToolOutput,
    ToolSpec,
)
from shared.domain.tools import PermissionGrade, ToolGroup

_RATING_TITLES = {"good": "좋음", "bad": "나쁨"}


class RateLastAnswerTool(Tool):
    """방금 한 답을 평가하는 도구."""

    def __init__(self, *, feedback: FeedbackService) -> None:
        self._feedback = feedback
        self._spec = ToolSpec(
            name="rate_last_answer",
            title="방금 답 평가하기",
            description=(
                "사용자가 바로 앞의 답이 좋았다거나 나빴다고 말했을 때, 그 평가를 남깁니다. "
                "좋았다고 하면 good, 틀렸거나 마음에 들지 않는다고 하면 bad를 넣습니다. "
                "사용자가 평가하는 말을 하지 않았으면 부르지 않습니다."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "rating": {
                        "type": "string",
                        "enum": ["good", "bad"],
                        "description": "좋음은 good, 나쁨은 bad",
                    }
                },
                "required": ["rating"],
                "additionalProperties": False,
            },
            base_grade=PermissionGrade.LIGHT,
            group=ToolGroup.FEEDBACK,
        )

    @property
    def spec(self) -> ToolSpec:
        """도구의 등록 항목."""
        return self._spec

    async def summarize(self, arguments: dict[str, Any]) -> ActionSummary:
        """어떤 평가를 남기려는지 요약합니다."""
        return ActionSummary(
            title=self._spec.title,
            target=_RATING_TITLES[str(arguments["rating"])],
            impact="대화 화면에서 언제든 바꾸거나 거둘 수 있습니다.",
        )

    async def run(self, arguments: dict[str, Any], context: ToolContext) -> ToolOutput:
        """이 대화에서 가장 나중에 한 답에 평가를 남깁니다."""
        if context.conversation_id is None:
            raise ToolError("평가할 답이 없습니다.")

        rating = str(arguments["rating"])
        body = FeedbackBody.model_validate({"rating": rating})
        try:
            await self._feedback.leave_on_last_answer(
                context.conversation_id, body, channel=context.channel
            )
        except ApiError as error:
            if error.code == "feedback_collection_off":
                return ToolOutput(
                    text="평가를 모으지 않도록 꺼 두어서 남기지 않았습니다.", summary="수집 꺼짐"
                )
            raise ToolError("평가할 답이 없습니다.") from error
        return ToolOutput(text="평가를 남겼습니다.", summary=_RATING_TITLES[rating])
