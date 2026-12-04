"""
@file collected_record_service.py
@description service 계층(SVC-FB-09) — 모은 기록(학습 표본, 평가와 고친 답, 입력의 전문)을 한꺼번에 지웁니다(TR-13).
@module backend.app.services.collected_record_service

대화와 그 메시지, 수치만 담은 실행 기록, 이미 만든 묶음의 파일은 건드리지 않습니다.
묶음을 만드는 중에는 읽던 표본이 사라지므로 지우지 않습니다.
"""

import logging

from backend.app.core.errors import ApiError
from backend.app.schemas.feedback import CollectedClearView
from backend.app.services.input_record_service import InputRecordService
from shared.db.engine import SessionFactory, session_scope
from shared.db.repositories.dataset_export_repository import DatasetExportRepository
from shared.db.repositories.feedback_repository import FeedbackRepository
from shared.db.repositories.sample_repository import SampleRepository

logger = logging.getLogger(__name__)


class CollectedRecordService:
    """
    모은 기록을 지우는 서비스.

    @param session_factory: DB 세션을 만드는 공장
    @param input_records: 입력 기록 서비스. 입력의 전문 파일을 지웁니다.
    """

    def __init__(
        self, *, session_factory: SessionFactory, input_records: InputRecordService
    ) -> None:
        self._session_factory = session_factory
        self._input_records = input_records

    async def clear(self) -> CollectedClearView:
        """
        학습 표본(후보, 확정, 제외), 평가와 고친 답, 입력의 전문을 모두 지웁니다.

        @returns: 지운 것의 수
        @raises ApiError 묶음을 만드는 중일 때(409)
        """
        # 1) 표본과 피드백을 한 트랜잭션에서 지웁니다. 피드백을 남기면 표본이 다시 생깁니다.
        async with session_scope(self._session_factory) as session:
            if await DatasetExportRepository(session).has_building():
                raise ApiError(409, "export_in_progress", "만드는 중인 묶음이 있습니다")
            samples = await SampleRepository(session).delete_all()
            feedback = await FeedbackRepository(session).delete_all()

        # 2) 입력의 전문은 파일이 함께 있어 따로 지웁니다.
        inputs = await self._input_records.forget_all()

        logger.info(
            "모은 기록을 지웠습니다: 표본 %d건, 피드백 %d건, 입력 기록 %d건",
            samples,
            feedback,
            inputs,
        )
        return CollectedClearView(samples=samples, feedback=feedback, inputs=inputs)
