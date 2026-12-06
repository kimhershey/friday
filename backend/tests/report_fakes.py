"""
@file report_fakes.py
@description 보고를 말로 알리는 서비스의 테스트가 함께 쓰는 준비물입니다(AG-06, VR-12).
@module backend.tests.report_fakes

테스트는 DB 하나를 함께 쓰고 사이에 비우지 않습니다. 다른 테스트가 남긴 끝난 작업과 듣지 못한 보고가
알림 서비스의 테스트에서 말로 나오지 않게 치웁니다.
"""

from datetime import UTC, datetime

from sqlalchemy import delete, update

from backend.app.services.unheard_report_service import UNHEARD_REPORTS_SETTING_KEY
from shared.db.engine import SessionFactory, session_scope
from shared.db.tables.jobs import JobRow
from shared.db.tables.settings import SettingRow


async def forget_reports(factory: SessionFactory) -> None:
    """
    남아 있는 보고를 치웁니다: 끝난 작업은 모두 알린 것으로 적고, 듣지 못한 보고는 지웁니다.

    @param factory: DB 세션을 만드는 공장
    """
    async with session_scope(factory) as session:
        await session.execute(
            update(JobRow)
            .where(JobRow.finished_at.is_not(None), JobRow.reported_at.is_(None))
            .values(reported_at=datetime.now(UTC))
        )
        await session.execute(
            delete(SettingRow).where(SettingRow.key == UNHEARD_REPORTS_SETTING_KEY)
        )
