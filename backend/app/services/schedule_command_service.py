"""
@file schedule_command_service.py
@description service 계층(SVC-SCHD-06) — 시각이 된 명령 예약과 전원 예약을 사람 없이 수행하고 결과를 기록합니다(SC-04, PW-01).
@module backend.app.services.schedule_command_service

작업 실행기의 예약 시계가 수행 기록(schedule_runs)을 넣으면, 여기서 간격마다 기다리는 명령 예약을
하나씩 집어 수행합니다. 모델과 도구가 백엔드에 있으므로 수행은 백엔드가 맡습니다.

- 한 번에 하나만 수행합니다. 추론 엔진이 하나이고, 두 명령이 PC를 함께 다루면 섞이기 때문입니다.
- 모델이 준비되지 않았으면 한동안 기다렸다 다시 해 봅니다(모델이 올라온 뒤 실행).
- 결과는 수행 기록에 적고, 화면에 카드로 띄우고, 프라이데이가 말해도 되는 틈에 소리 내어 알립니다.
- 수행하던 중에 백엔드가 내려가면 다시 수행하지 않습니다. 반쯤 한 일을 되풀이하지 않기 위해서입니다.
- 전원 예약("30분 뒤에 꺼 줘")도 같은 줄에 섭니다. 명령을 수행하는 도중에 PC가 꺼지지 않게 하기 위해서입니다.
  승인은 예약을 맞출 때 받았으므로 다시 묻지 않고, 곧 한다고 말한 뒤 호스트 에이전트에 시킵니다.
"""

import asyncio
import logging
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy.exc import SQLAlchemyError

from backend.app.schemas.alarms import ResultView
from backend.app.services.host_control_service import HostControlError
from backend.app.services.power_off_service import PowerOffService
from backend.app.services.schedule_notice_phrases import (
    AFTER_BUSY,
    AFTER_FAILED,
    AFTER_IN_USE,
    AFTER_PUT_BACK,
    AFTER_UNKNOWN,
    SUMMARY_ERROR,
    SUMMARY_NO_ANSWER,
    SUMMARY_NOT_READY,
    SUMMARY_POWER_DONE,
    SUMMARY_POWER_FAILED,
    SUMMARY_RESTARTED,
    SUMMARY_STOPPED,
    SUMMARY_TIMED_OUT,
    command_done_notice,
    command_failed_notice,
    power_due_notice,
    refused_summary,
)
from backend.app.services.schedule_notice_service import ScheduleNoticeService
from backend.app.services.unattended_turn_service import NotReadyError, UnattendedTurnService
from shared.config.settings import ScheduleClockSettings
from shared.db.engine import SessionFactory, session_scope
from shared.db.repositories.schedules_repository import SchedulesRepository
from shared.domain.schedules import RunStatus, ScheduleKind
from shared.domain.tools import PermissionGrade
from shared.protocol.host_control import PowerAction

logger = logging.getLogger(__name__)

_KINDS = (ScheduleKind.COMMAND, ScheduleKind.POWER)
# 호스트 에이전트가 전원 동작을 받아들이기를 기다리는 시간(초).
_POWER_SECONDS = 20.0
# 사용자가 PC를 쓰고 있는지 호스트 에이전트에 묻는 데 주는 시간(초).
_IDLE_SECONDS = 5.0
_PENDING = (RunStatus.PENDING,)
_RUNNING = (RunStatus.RUNNING,)
# 수행 기록에 남기는 결과 글의 최대 글자 수.
_MAX_SUMMARY_CHARACTERS = 4000


@dataclass(frozen=True)
class _Job:
    """
    집어 든 명령 예약이나 전원 예약 하나.

    @param run_id: 수행 기록의 번호
    @param kind: 명령 예약인지 전원 예약인지
    @param title: 예약의 이름
    @param command: 시킬 일. 전원 예약이면 전원 동작의 부호
    @param max_grade: 묻지 않고 써도 되는 도구의 가장 높은 등급
    @param created_at: 수행 기록이 생긴 시각. 모델을 얼마나 기다렸는지 셀 때 씁니다.
    @param shuts_down_after: 끝나면 PC를 다시 끌지(PW-04)
    """

    run_id: uuid.UUID
    kind: ScheduleKind
    title: str
    command: str
    max_grade: PermissionGrade
    created_at: datetime
    shuts_down_after: bool = False


class ScheduleCommandService:
    """
    명령 예약과 전원 예약을 수행하는 서비스.

    @param session_factory: DB 세션을 만드는 공장
    @param turns: 사람 없이 명령 하나를 수행하는 서비스
    @param power_off: 전원 동작을 호스트 에이전트에 시키는 서비스. 전원 예약이 씁니다.
    @param notices: 결과를 말로 알리는 서비스
    @param settings: 살피는 간격, 모델을 기다리는 시간, 수행하는 시간의 한도
    @param now: 지금 시각(UTC)을 주는 함수. 테스트에서 바꿉니다.
    """

    def __init__(
        self,
        *,
        session_factory: SessionFactory,
        turns: UnattendedTurnService,
        power_off: PowerOffService,
        notices: ScheduleNoticeService,
        settings: ScheduleClockSettings,
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._session_factory = session_factory
        self._turns = turns
        self._power_off = power_off
        self._notices = notices
        self._settings = settings
        self._now = now
        self._working: asyncio.Task[None] | None = None
        # 모델이 준비되지 않았을 때, 이 시각까지는 다시 집지 않습니다.
        self._retry_at: datetime | None = None
        self._stop = asyncio.Event()
        self._loop: asyncio.Task[None] | None = None

    # ── 돌리기 ───────────────────────────────────────────────

    async def close_stale(self) -> int:
        """
        앞선 실행에서 수행하다 남은 명령 예약과 전원 예약을 실패로 닫습니다. 백엔드가 뜰 때 부릅니다.

        DB에 닿지 못해도 백엔드는 뜹니다.

        @returns: 닫은 건수
        """
        now = self._now()
        try:
            async with session_scope(self._session_factory) as session:
                runs = await SchedulesRepository(session).claim_runs(
                    statuses=_RUNNING, kinds=_KINDS, skip_locked=False
                )
                for run in runs:
                    run.status = RunStatus.FAILED.value
                    run.result_summary = SUMMARY_RESTARTED
                    run.finished_at = now
                count = len(runs)
        except (SQLAlchemyError, OSError):
            logger.warning("명령 예약: 수행하다 남은 기록을 닫지 못했습니다(DB에 닿지 못함)")
            return 0
        if count:
            logger.info("명령 예약: 앞선 실행에서 수행하다 남은 %d건을 실패로 닫았습니다", count)
        return count

    def start(self) -> None:
        """간격마다 살피기 시작합니다. 백엔드가 뜰 때 부릅니다."""
        if self._loop is None:
            self._loop = asyncio.create_task(self._run())

    async def aclose(self) -> None:
        """살피기를 그만두고, 수행하던 명령을 멈춥니다."""
        self._stop.set()
        tasks = [task for task in (self._loop, self._working) if task is not None]
        if self._working is not None:
            self._working.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)

    async def drain(self) -> None:
        """수행하고 있는 명령이 끝나기를 기다립니다. 테스트에서 씁니다."""
        if self._working is not None:
            await asyncio.gather(self._working, return_exceptions=True)

    async def _run(self) -> None:
        """멈추라는 신호가 올 때까지 간격마다 살핍니다. 한 번 실패해도 다음에 다시 봅니다."""
        is_failing = False
        while not self._stop.is_set():
            try:
                await self.tick()
                is_failing = False
            except Exception:
                # DB가 내려가 있는 동안 같은 오류를 간격마다 되풀이해 적지 않습니다.
                if not is_failing:
                    logger.exception("명령 예약을 살피지 못했습니다. 다음 간격에 다시 봅니다")
                is_failing = True
            try:
                await asyncio.wait_for(self._stop.wait(), self._settings.tick_seconds)
            except TimeoutError:
                continue

    async def tick(self) -> None:
        """기다리는 예약이 있고 지금 수행하는 것이 없으면 하나를 집어 수행하기 시작합니다."""
        if self._working is not None and not self._working.done():
            return
        if self._retry_at is not None and self._now() < self._retry_at:
            return
        job = await self._pick()
        if job is None:
            return
        self._working = asyncio.create_task(self._perform(job))

    # ── 수행 ────────────────────────────────────────────────

    async def _pick(self) -> _Job | None:
        """기다리는 명령 예약과 전원 예약 가운데 가장 먼저 생긴 것을 집어, 수행 중으로 적습니다."""
        async with session_scope(self._session_factory) as session:
            runs = await SchedulesRepository(session).claim_runs(
                statuses=_PENDING, kinds=_KINDS, limit=1
            )
            if not runs:
                return None
            run = runs[0]
            run.status = RunStatus.RUNNING.value
            return _Job(
                run_id=run.id,
                kind=ScheduleKind(run.kind),
                title=run.title,
                command=run.command or "",
                max_grade=PermissionGrade(run.unattended_grade),
                created_at=run.created_at,
                shuts_down_after=run.shuts_down_after,
            )

    async def _perform(self, job: _Job) -> None:
        """집어 든 예약 하나를 종류에 맞게 수행하고 결과를 기록합니다."""
        if job.kind is ScheduleKind.POWER:
            await self._perform_power(job)
            return
        await self._perform_command(job)

    async def _perform_power(self, job: _Job) -> None:
        """미뤄 둔 전원 동작을 호스트 에이전트에 시킵니다. 승인은 예약을 맞출 때 받았습니다."""
        try:
            action = PowerAction(job.command)
        except ValueError:
            logger.error("전원 예약에 알 수 없는 동작이 적혀 있습니다")
            await self._fail(job, SUMMARY_POWER_FAILED)
            return

        # 호스트 에이전트는 받아들인 뒤 잠깐 틈을 두고 수행합니다. 그 사이에 곧 한다고 말합니다.
        # 종료인데 PC를 깨워야 하는 예약이 있으면 최대 절전으로 바꾸고, 그 까닭도 말합니다(PW-02).
        plan = await self._power_off.plan(action)
        # 그때만 뜻이 있는 안내입니다. 듣지 못해도 나중에 다시 알리지 않습니다.
        self._notices.announce(power_due_notice(job.title, plan.reason), is_kept=False)
        try:
            outcome = await self._power_off.run(plan, timeout_seconds=_POWER_SECONDS)
        except HostControlError as error:
            logger.warning("전원 예약을 수행하지 못했습니다: %s", error.detail)
            await self._fail(job, SUMMARY_POWER_FAILED)
            return
        # PC가 꺼지기 전에 적어 둡니다. 다음에 켜졌을 때 수행하다 만 것으로 보이지 않게 합니다.
        summary = SUMMARY_POWER_DONE
        if outcome.note is not None:
            summary = f"{summary} {outcome.note}"
        await self._finish(job, RunStatus.SUCCEEDED, summary)

    async def _perform_command(self, job: _Job) -> None:
        """명령 하나를 수행하고 결과를 기록합니다."""
        try:
            async with asyncio.timeout(self._settings.command_timeout_seconds):
                result = await self._turns.run(
                    job.command, title=job.title, max_grade=job.max_grade
                )
        except NotReadyError as error:
            await self._wait_or_give_up(job, error)
            return
        except TimeoutError:
            await self._fail(job, SUMMARY_TIMED_OUT)
            return
        except Exception:
            logger.exception("명령 예약을 수행하지 못했습니다")
            await self._fail(job, SUMMARY_ERROR)
            return

        # 허락하지 않은 동작이 거부됐으면, 모델이 했다고 답했더라도 하지 못한 까닭을 남깁니다.
        if result.refused:
            await self._fail(job, refused_summary(result.refused))
            return
        # 끝까지 하지 못했으면, 모델이 남긴 말이 있더라도 실패로 남깁니다.
        if not result.is_completed:
            await self._fail(job, result.answer or SUMMARY_STOPPED)
            return
        summary = result.answer or SUMMARY_NO_ANSWER
        await self._conclude(
            job, RunStatus.SUCCEEDED, summary, command_done_notice(job.title, summary)
        )

    async def _wait_or_give_up(self, job: _Job, error: NotReadyError) -> None:
        """모델이 준비되지 않았습니다. 기다릴 시간이 남았으면 되돌려 놓고, 아니면 실패로 남깁니다."""
        now = self._now()
        waited = now - job.created_at
        if waited > timedelta(seconds=self._settings.command_wait_seconds):
            logger.warning("모델이 준비되지 않아 명령 예약을 그만둡니다: %s", error.reason.value)
            await self._fail(job, SUMMARY_NOT_READY)
            return
        await self._finish(job, RunStatus.PENDING, None)
        self._retry_at = now + timedelta(seconds=self._settings.command_retry_seconds)

    async def _fail(self, job: _Job, reason: str) -> None:
        """실패로 적고, 하지 못했다고 알립니다."""
        await self._conclude(
            job, RunStatus.FAILED, reason, command_failed_notice(job.title, reason)
        )

    async def _conclude(self, job: _Job, status: RunStatus, summary: str, notice: str) -> None:
        """
        끝난 예약을 마무리합니다: "끝나면 다시 끄기"를 골랐으면 PC를 다시 내리고, 결과를 적고, 말로 알립니다.

        @param status: 잘 끝났는지, 실패했는지
        @param summary: 결과의 글
        @param notice: 결과를 알리는 말. PC를 다시 내릴 때는 들을 사람이 없으므로 말하지 않습니다.
        """
        after_note, is_going_down = await self._put_back(job)
        if after_note is not None:
            summary = f"{summary} {after_note}"
        # PC가 내려가기 전에 적어 둡니다.
        await self._finish(job, status, summary)
        if not is_going_down:
            self._notices.announce(notice)

    async def _put_back(self, job: _Job) -> tuple[str | None, bool]:
        """
        "끝나면 다시 끄기"를 고른 명령 예약이면 PC를 다시 내립니다(PW-04).

        사용자가 PC를 쓰고 있거나, 쓰고 있는지 알 수 없거나, 다른 예약이 남아 있으면 내리지 않습니다.

        @returns: 결과 뒤에 붙일 글(고르지 않았으면 None)과, PC가 곧 내려가는지
        """
        if not job.shuts_down_after or job.kind is not ScheduleKind.COMMAND:
            return None, False

        # 1) 다른 알람이 울리고 있거나 다른 예약이 수행을 기다리면 그대로 둡니다.
        try:
            async with session_scope(self._session_factory) as session:
                is_busy = await SchedulesRepository(session).has_other_active_runs(job.run_id)
        except (SQLAlchemyError, OSError):
            logger.warning("남은 예약을 읽지 못해 PC를 다시 끄지 않습니다", exc_info=True)
            return AFTER_UNKNOWN, False
        if is_busy:
            return AFTER_BUSY, False

        # 2) 사용자가 방금까지 키보드나 마우스를 썼으면 끄지 않습니다.
        try:
            idle_seconds = await self._power_off.user_idle_seconds(timeout_seconds=_IDLE_SECONDS)
        except HostControlError as error:
            logger.warning("입력이 없던 시간을 알아보지 못했습니다: %s", error.detail)
            return AFTER_UNKNOWN, False
        if idle_seconds < self._settings.shutdown_idle_seconds:
            return AFTER_IN_USE, False

        # 3) 다시 내립니다. 호스트 에이전트는 받아들인 뒤 잠깐 틈을 두고 수행합니다.
        try:
            accepted = await self._power_off.put_back_to_sleep(timeout_seconds=_POWER_SECONDS)
        except HostControlError as error:
            logger.warning("예약을 마친 뒤 PC를 다시 끄지 못했습니다: %s", error.detail)
            return AFTER_FAILED, False
        return AFTER_PUT_BACK.get(accepted.action, AFTER_PUT_BACK[PowerAction.HIBERNATE]), True

    async def _finish(self, job: _Job, status: RunStatus, summary: str | None) -> None:
        """
        수행 기록에 상태와 결과를 적습니다.

        @param status: 새 상태. 다시 기다리게 할 때는 PENDING
        @param summary: 결과의 글. 다시 기다리게 할 때는 None
        """
        is_finished = status is not RunStatus.PENDING
        finished_at = self._now()
        async with session_scope(self._session_factory) as session:
            run = await SchedulesRepository(session).get_run(job.run_id)
            if run is None:
                return
            run.status = status.value
            if summary is not None:
                run.result_summary = summary[:_MAX_SUMMARY_CHARACTERS]
            if is_finished:
                run.finished_at = finished_at
        if is_finished and summary is not None:
            self._show(job, status, summary[:_MAX_SUMMARY_CHARACTERS], finished_at)

    def _show(self, job: _Job, status: RunStatus, summary: str, finished_at: datetime) -> None:
        """끝난 결과를 화면에 띄웁니다. 잘 끝난 전원 동작은 PC가 곧 꺼지므로 띄우지 않습니다."""
        is_succeeded = status is RunStatus.SUCCEEDED
        is_power = job.kind is ScheduleKind.POWER
        if is_power and is_succeeded:
            return
        self._notices.show_result(
            ResultView(
                id=job.run_id,
                kind="power" if is_power else "command",
                title=job.title,
                status="succeeded" if is_succeeded else "failed",
                summary=summary,
                finished_at=finished_at,
            )
        )
