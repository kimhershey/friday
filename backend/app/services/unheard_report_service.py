"""
@file unheard_report_service.py
@description service 계층(SVC-SCHD) — 사용자가 듣지 못한 보고를 적어 두었다가 다음 대화에서 다시 알릴 수 있게 내줍니다(VR-12).
@module backend.app.services.unheard_report_service

말할 틈이 없었거나(조용한 시간, 호스트 에이전트가 떨어져 있음) 말하다 끊긴 보고를 설정 표에 적어 둡니다.
백엔드가 다시 떠도 남습니다. 너무 오래된 것과 너무 많은 것은 버립니다.
"""

import asyncio
import logging
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy.exc import SQLAlchemyError

from shared.db.engine import SessionFactory, session_scope
from shared.db.repositories.settings_repository import SettingsRepository

logger = logging.getLogger(__name__)

UNHEARD_REPORTS_SETTING_KEY = "voice.unheard_reports"
# 적어 두는 보고의 최대 건수. 넘으면 오래된 것부터 버립니다.
MAX_UNHEARD_REPORTS = 10
# 적어 둔 보고를 두는 기간. 지나면 다시 알리지 않습니다(작업 창과 예약 창에는 남습니다).
UNHEARD_KEEP = timedelta(days=3)
# 보고 하나의 글의 최대 길이.
_MAX_TEXT_LENGTH = 1000


@dataclass(frozen=True)
class UnheardReport:
    """
    듣지 못한 보고 하나.

    @param text: 말하려던 글
    @param at: 적어 둔 시각(UTC)
    """

    text: str
    at: datetime


def _parse(stored: object) -> list[UnheardReport]:
    """설정 표에 적힌 값을 보고의 목록으로 풉니다. 모양이 맞지 않는 것은 버립니다."""
    if not isinstance(stored, list):
        return []
    reports: list[UnheardReport] = []
    for item in stored:
        if not isinstance(item, dict):
            continue
        text = item.get("text")
        at_text = item.get("at")
        if not isinstance(text, str) or not isinstance(at_text, str):
            continue
        try:
            at = datetime.fromisoformat(at_text)
        except ValueError:
            continue
        if at.tzinfo is None:
            continue
        reports.append(UnheardReport(text=text, at=at))
    return reports


def _to_setting(reports: Sequence[UnheardReport]) -> list[dict[str, str]]:
    return [{"text": report.text, "at": report.at.isoformat()} for report in reports]


class UnheardReportService:
    """듣지 못한 보고를 적어 두는 서비스. DB를 쓸 수 없으면 적지 못한 채로 넘어갑니다."""

    def __init__(
        self,
        *,
        session_factory: SessionFactory,
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        """
        @param session_factory: DB 세션을 만드는 공장
        @param now: 지금 시각(UTC)을 주는 함수. 테스트에서 바꿉니다.
        """
        self._session_factory = session_factory
        self._now = now
        # 읽고 고쳐 쓰는 사이에 다른 보고가 끼어들지 않게 합니다.
        self._lock = asyncio.Lock()

    async def add(self, text: str) -> UnheardReport:
        """
        듣지 못한 보고 하나를 적어 둡니다.

        @param text: 말하려던 글
        @returns: 적어 둔 보고
        """
        report = UnheardReport(text=text[:_MAX_TEXT_LENGTH], at=self._now())
        await self._change(lambda kept: [*kept, report])
        return report

    async def list_reports(self) -> tuple[UnheardReport, ...]:
        """
        적어 둔 보고를 오래된 것부터 내줍니다. 너무 오래된 것은 빼고 내줍니다.

        @returns: 다시 알릴 보고. 없거나 읽지 못하면 빈 묶음
        """
        try:
            async with session_scope(self._session_factory) as session:
                stored = await SettingsRepository(session).get(UNHEARD_REPORTS_SETTING_KEY)
        except (SQLAlchemyError, OSError):
            logger.warning("듣지 못한 보고를 읽지 못했습니다")
            return ()
        return tuple(self._fresh(_parse(stored)))

    async def discard(self, reports: Sequence[UnheardReport]) -> None:
        """
        다시 알린 보고를 지웁니다.

        @param reports: 지울 보고
        """
        gone = set(reports)
        await self._change(lambda kept: [report for report in kept if report not in gone])

    def _fresh(self, reports: Sequence[UnheardReport]) -> list[UnheardReport]:
        """너무 오래된 보고를 뺍니다."""
        oldest = self._now() - UNHEARD_KEEP
        return [report for report in reports if report.at >= oldest]

    async def _change(self, edit: Callable[[list[UnheardReport]], list[UnheardReport]]) -> None:
        """적어 둔 목록을 읽어 고친 뒤 다시 적습니다. 오래된 것과 넘치는 것은 이때 버립니다."""
        async with self._lock:
            try:
                async with session_scope(self._session_factory) as session:
                    settings = SettingsRepository(session)
                    kept = self._fresh(_parse(await settings.get(UNHEARD_REPORTS_SETTING_KEY)))
                    changed = edit(kept)[-MAX_UNHEARD_REPORTS:]
                    if changed:
                        await settings.set(UNHEARD_REPORTS_SETTING_KEY, _to_setting(changed))
                    else:
                        await settings.delete(UNHEARD_REPORTS_SETTING_KEY)
            except (SQLAlchemyError, OSError):
                logger.warning("듣지 못한 보고를 적지 못했습니다")
