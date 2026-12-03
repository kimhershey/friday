"""
@file schedule_notice_service.py
@description service 계층(SVC-SCHD-04) — 울리는 알람과 알림, 예약을 수행한 결과를 화면에 알리고, 알림과 놓친 예약을 말로 알립니다(SC-03, SC-04, SC-06).
@module backend.app.services.schedule_notice_service

알람과 알림의 상태는 작업 실행기가 수행 기록(schedule_runs)에 적습니다. 여기서는 간격마다 그 기록을
읽어 세 가지를 합니다.

1. 지금 울리는 알람과 알림의 목록이 바뀌면 상태 스트림으로 화면에 알립니다.
2. 새로 울리기 시작한 알림을 한 번 말합니다. 알람의 소리는 호스트 에이전트가 따로 냅니다.
3. PC가 꺼져 있거나 잠들어 있어 제때 하지 못한 예약을 다음에 켜졌을 때 한 번 말합니다.

명령 예약을 수행한 결과는 수행한 쪽이 맡기면 화면에 카드로 띄워 두고, 사용자가 닫으면 거둡니다.
카드는 백엔드가 떠 있는 동안에만 들고 있습니다. 결과의 글은 수행 기록에 남아 예약 창에서 다시 볼 수 있습니다.

모델을 쓰지 않으므로 추론 엔진이 내려가 있어도 알림은 나갑니다.
조용한 시간에는 화면에만 알립니다. 알림은 설정에 따라 말하기도 하고, 놓친 예약의 보고는 그 시간이 끝난 뒤에 말합니다.
"""

import asyncio
import logging
import uuid
from collections import deque
from collections.abc import Callable
from datetime import UTC, datetime, timedelta

from backend.app.schemas.alarms import (
    EVENT_ALARMS,
    EVENT_SCHEDULE_RESULTS,
    ResultList,
    ResultView,
    RingingList,
    RingingView,
)
from backend.app.services.alarm_service import AlarmService
from backend.app.services.host_connection_service import HostConnectionService
from backend.app.services.quiet_hours_service import QuietHoursService
from backend.app.services.schedule_notice_phrases import missed_report, reminder_notice
from backend.app.services.speech_service import SpeechService
from backend.app.services.status_stream_service import StatusStreamService
from backend.app.services.voice_session_service import VoiceSessionService
from shared.config.settings import AlarmSettings
from shared.db.engine import SessionFactory, session_scope
from shared.db.repositories.schedules_repository import SchedulesRepository
from shared.db.tables.schedules import ScheduleRunRow
from shared.domain.schedules import RunStatus, ScheduleKind
from shared.domain.voice import VoiceState

logger = logging.getLogger(__name__)

_KINDS = (ScheduleKind.ALARM, ScheduleKind.REMINDER)
_RINGING = (RunStatus.RINGING,)
# 프라이데이가 먼저 말을 꺼내도 되는 음성 상태. 듣거나 답하는 중에는 끼어들지 않습니다.
_FREE_STATES = frozenset({VoiceState.IDLE, VoiceState.MUTED})
# 울리기 시작한 지 이만큼 지난 알림은 말하지 않고 화면에만 둡니다(백엔드가 내려가 있다 늦게 본 것).
_FRESH = timedelta(minutes=2)
# 맡은 안내(명령 예약의 결과)를 말할 틈을 기다리는 시간. 지나면 말하지 않고 기록에만 둡니다.
_ANNOUNCE_KEEP = timedelta(minutes=10)
# 화면에 띄워 두는 결과의 최대 건수. 넘으면 오래된 것부터 거둡니다.
_MAX_SHOWN_RESULTS = 5

type _Spoken = tuple[uuid.UUID, datetime]


def _view(run: ScheduleRunRow) -> RingingView:
    """울리는 수행 기록을 화면에 보낼 모양으로 바꿉니다."""
    assert run.ring_at is not None  # noqa: S101
    kind = "alarm" if run.kind == ScheduleKind.ALARM.value else "reminder"
    return RingingView(
        id=run.id,
        kind=kind,
        title=run.title,
        expected_at=run.expected_at,
        ringing_since=run.ring_at,
    )


class ScheduleNoticeService:
    """
    알람과 예약을 사용자에게 알리는 서비스.

    @param session_factory: DB 세션을 만드는 공장
    @param speech: 말하기 서비스
    @param voice: 음성 세션 서비스. 듣거나 답하는 중인지 봅니다.
    @param host: 호스트 에이전트 연결. 붙어 있을 때만 말합니다.
    @param stream: 상태를 화면으로 넘기는 상태 전달 서비스
    @param alarms: 알람 서비스. 알림을 말한 뒤 대답을 듣게 합니다.
    @param quiet: 조용한 시간 서비스. 지금 소리 내어 알려도 되는지 묻습니다.
    @param settings: 살피는 간격과, 알림을 말한 뒤 대답을 듣는 시간
    @param now: 지금 시각(UTC)을 주는 함수. 테스트에서 바꿉니다.
    """

    def __init__(
        self,
        *,
        session_factory: SessionFactory,
        speech: SpeechService,
        voice: VoiceSessionService,
        host: HostConnectionService,
        stream: StatusStreamService,
        alarms: AlarmService,
        quiet: QuietHoursService,
        settings: AlarmSettings,
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._session_factory = session_factory
        self._speech = speech
        self._voice = voice
        self._host = host
        self._stream = stream
        self._alarms = alarms
        self._quiet = quiet
        self._settings = settings
        self._now = now
        self._ringing = RingingList()
        # 이미 말한 알림. 미뤘다 다시 울리면 울리기 시작한 시각이 달라져 다시 말합니다.
        self._spoken: set[_Spoken] = set()
        self._speaking: set[asyncio.Task[None]] = set()
        # 말할 틈을 기다리는 안내와, 그 안내를 버리는 시각.
        self._waiting: deque[tuple[str, datetime]] = deque()
        # 화면에서 아직 닫지 않은 결과(새로 끝난 것부터).
        self._results: tuple[ResultView, ...] = ()
        self._stop = asyncio.Event()
        # 알람이나 알림을 끄거나 미뤘다는 알림. 다음 간격을 기다리지 않고 바로 다시 살핍니다.
        self._wake = asyncio.Event()
        self._loop: asyncio.Task[None] | None = None
        self._alarms.set_change_listener(self._wake.set)
        self._stream.publish(EVENT_ALARMS, self._ringing, keep=True)
        self._stream.publish(EVENT_SCHEDULE_RESULTS, ResultList(), keep=True)

    @property
    def ringing(self) -> RingingList:
        """마지막으로 본, 울리는 알람과 알림의 목록."""
        return self._ringing

    @property
    def results(self) -> ResultList:
        """화면에서 아직 닫지 않은 결과의 목록."""
        return ResultList(items=self._results)

    def show_result(self, result: ResultView) -> None:
        """
        예약을 수행한 결과 하나를 화면에 띄웁니다. 사용자가 닫을 때까지 둡니다.

        @param result: 끝난 수행 기록의 요약
        """
        others = tuple(item for item in self._results if item.id != result.id)
        self._results = (result, *others)[:_MAX_SHOWN_RESULTS]
        self._publish_results()

    def dismiss_result(self, run_id: uuid.UUID) -> None:
        """
        화면에 띄워 둔 결과 하나를 거둡니다. 이미 거둔 것이면 아무 일도 하지 않습니다.

        @param run_id: 수행 기록의 번호
        """
        kept = tuple(item for item in self._results if item.id != run_id)
        if len(kept) == len(self._results):
            return
        self._results = kept
        self._publish_results()

    def _publish_results(self) -> None:
        """결과의 목록을 화면에 알립니다."""
        self._stream.publish(EVENT_SCHEDULE_RESULTS, self.results, keep=True)

    def announce(self, text: str) -> None:
        """
        안내 하나를 맡깁니다. 프라이데이가 말해도 되는 틈에 차례대로 말합니다.

        듣거나 답하는 중이면 기다렸다 말하고, 너무 오래 틈이 없으면 말하지 않습니다.

        @param text: 말할 글. 대화 기록에는 남기지 않습니다.
        """
        self._waiting.append((text, self._now() + _ANNOUNCE_KEEP))

    # ── 돌리기 ───────────────────────────────────────────────

    def start(self) -> None:
        """간격마다 살피기 시작합니다. 백엔드가 뜰 때 부릅니다."""
        if self._loop is None:
            self._loop = asyncio.create_task(self._run())

    async def aclose(self) -> None:
        """살피기를 그만둡니다. 하던 말은 말하기 서비스가 끝냅니다."""
        self._stop.set()
        self._wake.set()
        tasks = [*self._speaking]
        if self._loop is not None:
            tasks.append(self._loop)
        for task in self._speaking:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)

    async def drain(self) -> None:
        """하고 있는 말이 끝나기를 기다립니다. 테스트에서 씁니다."""
        if self._speaking:
            await asyncio.gather(*self._speaking, return_exceptions=True)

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
                    logger.exception("알람과 알림을 살피지 못했습니다. 다음 간격에 다시 봅니다")
                is_failing = True
            await self._pause()

    async def _pause(self) -> None:
        """다음에 살필 때까지 쉽니다. 알람이나 알림을 끄거나 미뤘다는 알림이 오면 바로 깹니다."""
        try:
            await asyncio.wait_for(self._wake.wait(), self._settings.notice_tick_seconds)
        except TimeoutError:
            return
        self._wake.clear()

    async def tick(self) -> None:
        """수행 기록을 한 번 살펴 화면에 알리고, 말할 것을 말합니다."""
        runs = await self._read_ringing()
        self._show(runs)
        self._speak_new_reminders(runs)
        await self._report_missed()
        self._speak_waiting()

    # ── 울리는 목록 ────────────────────────────────────────────

    async def _read_ringing(self) -> list[ScheduleRunRow]:
        """지금 울리는 알람과 알림을 먼저 울리기 시작한 것부터 읽습니다."""
        async with session_scope(self._session_factory) as session:
            rows = await SchedulesRepository(session).list_runs(statuses=_RINGING, kinds=_KINDS)
            runs = [run for run in rows if run.ring_at is not None]
        runs.sort(key=lambda run: (run.ring_at, str(run.id)))
        return runs

    def _show(self, runs: list[ScheduleRunRow]) -> None:
        """목록이 바뀌었으면 화면에 알립니다."""
        ringing = RingingList(items=tuple(_view(run) for run in runs))
        if ringing == self._ringing:
            return
        self._ringing = ringing
        self._stream.publish(EVENT_ALARMS, ringing, keep=True)

    # ── 알림 말하기 ────────────────────────────────────────────

    def _can_speak(self) -> bool:
        """지금 프라이데이가 먼저 말을 꺼내도 되는지 봅니다. 안내는 한 번에 하나만 합니다."""
        if self._speaking:
            return False
        return self._host.is_connected and self._voice.status.state in _FREE_STATES

    def _speak_new_reminders(self, runs: list[ScheduleRunRow]) -> None:
        """새로 울리기 시작한 알림을 한 번씩 말합니다."""
        now = self._now()
        ringing: set[_Spoken] = set()
        for run in runs:
            if run.kind != ScheduleKind.REMINDER.value or run.ring_at is None:
                continue
            key = (run.id, run.ring_at)
            ringing.add(key)
            if key in self._spoken:
                continue
            # 너무 늦게 본 알림은 말하지 않습니다. 화면에는 그대로 남습니다.
            if now - run.ring_at > _FRESH:
                self._spoken.add(key)
                continue
            # 조용한 시간에 알림을 울리지 않기로 했으면 말하지 않습니다. 화면에는 그대로 남습니다.
            if not self._quiet.speaks_reminders:
                self._spoken.add(key)
                continue
            # 듣거나 답하는 중이면 끼어들지 않고 다음에 다시 봅니다.
            if not self._can_speak():
                continue
            self._spoken.add(key)
            self._say(reminder_notice(run.title), listens_for_answer=True)
        # 그친 알림은 잊습니다.
        self._spoken &= ringing

    def _say(self, text: str, *, listens_for_answer: bool = False) -> None:
        """안내 하나를 말합니다. 끝나기를 기다리지 않습니다."""
        task = asyncio.create_task(self._deliver(text, listens_for_answer=listens_for_answer))
        self._speaking.add(task)
        task.add_done_callback(self._speaking.discard)

    async def _deliver(self, text: str, *, listens_for_answer: bool) -> None:
        """
        안내를 소리 내어 전합니다. 대화 기록에는 남기지 않습니다.

        @param text: 말할 글
        @param listens_for_answer: 다 말한 뒤 호출어 없이 대답("꺼 줘", "5분 뒤에 다시")을 들을지
        """
        answer_seconds = self._settings.reminder_answer_seconds
        follow_up = answer_seconds if listens_for_answer and answer_seconds > 0 else None
        speech = self._speech.begin(follow_up_seconds=follow_up)
        speech.say(text, is_recorded=False)
        speech.close()
        if not listens_for_answer:
            await speech.wait()
            return
        # 말하는 도중에 한 대답도 받도록 먼저 열어 두고, 다 말한 뒤부터 다시 잽니다.
        self._alarms.listen_for_reminder_answers()
        await speech.wait()
        self._alarms.listen_for_reminder_answers()

    def _speak_waiting(self) -> None:
        """맡아 둔 안내를 틈이 날 때 하나씩 말합니다."""
        now = self._now()
        # 너무 오래 기다린 안내는 버립니다.
        while self._waiting and self._waiting[0][1] < now:
            self._waiting.popleft()
        # 조용한 시간에는 말하지 않습니다. 그 사이에 오래된 안내는 위에서 버려집니다.
        if not self._quiet.speaks_reports:
            return
        if not self._waiting or not self._can_speak():
            return
        text, _expires_at = self._waiting.popleft()
        self._say(text)

    # ── 놓친 예약의 보고 ─────────────────────────────────────────

    async def _report_missed(self) -> None:
        """제때 하지 못한 예약이 있으면 한 번 말하고, 말했다고 적습니다. 조용한 시간에는 미뤄 둡니다."""
        if not self._quiet.speaks_reports or not self._can_speak():
            return
        async with session_scope(self._session_factory) as session:
            runs = await SchedulesRepository(session).claim_unreported_missed()
            if not runs:
                return
            now = self._now()
            for run in runs:
                run.reported_at = now
            titles = [run.title for run in runs]
            skipped = sum(1 for run in runs if run.status == RunStatus.MISSED.value)
        # 적은 뒤에 말합니다. 말하다 끊겨도 같은 보고를 되풀이하지 않습니다.
        self._say(missed_report(titles, skipped=skipped))
