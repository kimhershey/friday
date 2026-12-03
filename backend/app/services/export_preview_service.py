"""
@file export_preview_service.py
@description service 계층(SVC-FB-07) — 내보내기 전에 확정한 표본을 검사해 가릴 곳을 미리 보여 주고, 가릴 문구를 관리합니다(TR-12).
@module backend.app.services.export_preview_service

검사는 묶음을 만드는 작업이 쓰는 것과 같은 검사기(shared.privacy)로 합니다. 미리 보기는 화면에
바로 답해야 하므로 가장 나중에 바뀐 표본을 정해 둔 수까지만 검사하고, 묶음을 만들 때는 작업이
전부 검사합니다.
"""

import asyncio
from collections.abc import Sequence

from backend.app.schemas.dataset_exports import (
    ExportPreviewView,
    MaskedPhrasesBody,
    MaskedPhrasesView,
    MaskSegmentView,
    PreviewItemView,
)
from shared.db.engine import SessionFactory, session_scope
from shared.db.repositories.export_read_repository import ConfirmedPair, ExportReadRepository
from shared.db.repositories.settings_repository import SettingsRepository
from shared.domain.feedback import MASKED_PHRASES_SETTING_KEY
from shared.privacy.scan import MaskKind, PrivacyScanner, ScanResult, normalize_phrases

# 미리 보기에서 검사하는 표본의 수와, 화면에 보이는 표본의 수.
PREVIEW_SCAN_LIMIT = 2000
PREVIEW_ITEM_LIMIT = 20


def _segments(result: ScanResult) -> list[MaskSegmentView]:
    return [MaskSegmentView(text=segment.text, mask=segment.mask) for segment in result.segments]


def _scan_pairs(
    pairs: Sequence[ConfirmedPair], phrases: Sequence[str], *, sample_count: int
) -> ExportPreviewView:
    """
    표본의 쌍을 검사해 미리 보기를 만듭니다. DB에 닿지 않는 계산입니다.

    @param pairs: 검사할 쌍(가장 나중에 바뀐 것부터)
    @param phrases: 사용자가 등록한 가릴 문구
    @param sample_count: 확정한 표본의 전체 수
    """
    scanner = PrivacyScanner(phrases)
    totals = dict.fromkeys(MaskKind, 0)
    items: list[PreviewItemView] = []
    flagged_count = 0

    for pair in pairs:
        question = scanner.scan(pair.question)
        answer = scanner.scan(pair.output)
        mask_count = question.mask_count + answer.mask_count
        if mask_count == 0:
            continue
        # 종류마다의 수를 더하고, 화면에 보일 수까지만 토막을 담습니다.
        flagged_count += 1
        for kind in MaskKind:
            totals[kind] += question.counts[kind] + answer.counts[kind]
        if len(items) < PREVIEW_ITEM_LIMIT:
            items.append(
                PreviewItemView(
                    sample_id=pair.sample_id,
                    question=_segments(question),
                    answer=_segments(answer),
                    mask_count=mask_count,
                )
            )

    return ExportPreviewView(
        sample_count=sample_count,
        scanned_count=len(pairs),
        flagged_count=flagged_count,
        mask_total=sum(totals.values()),
        mask_counts=totals,
        items=items,
    )


class ExportPreviewService:
    """
    내보내기 미리 보기 서비스.

    @param session_factory: DB 세션을 만드는 공장
    """

    def __init__(self, *, session_factory: SessionFactory) -> None:
        self._session_factory = session_factory

    async def get_phrases(self) -> MaskedPhrasesView:
        """사용자가 등록한 가릴 문구를 읽습니다."""
        async with session_scope(self._session_factory) as session:
            stored = await SettingsRepository(session).get(MASKED_PHRASES_SETTING_KEY)
        return MaskedPhrasesView(phrases=normalize_phrases(stored))

    async def set_phrases(self, body: MaskedPhrasesBody) -> MaskedPhrasesView:
        """
        가릴 문구를 통째로 바꿉니다.

        @param body: 새 문구들
        """
        async with session_scope(self._session_factory) as session:
            await SettingsRepository(session).set(MASKED_PHRASES_SETTING_KEY, list(body.phrases))
        return MaskedPhrasesView(phrases=list(body.phrases))

    async def preview(self) -> ExportPreviewView:
        """확정한 표본을 검사해, 묶음에 적힐 모습과 가릴 곳의 수를 내줍니다."""
        phrases = (await self.get_phrases()).phrases
        async with session_scope(self._session_factory) as session:
            repository = ExportReadRepository(session)
            sample_count = await repository.count_confirmed()
            pairs = await repository.confirmed_pairs(limit=PREVIEW_SCAN_LIMIT, newest_first=True)
        # 긴 글이 많으면 검사가 길어질 수 있어 다른 요청을 막지 않게 따로 돌립니다.
        return await asyncio.to_thread(_scan_pairs, pairs, phrases, sample_count=sample_count)
