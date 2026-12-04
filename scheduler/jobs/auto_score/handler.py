"""
@file handler.py
@description 자동 점수(SCH-JOBS) — 평가가 없는 답에 자동 신호로 점수를 매기고, 켜 두었으면 채점 모델에도 보입니다(TR-10).
@module scheduler.jobs.auto_score.handler

두 단계로 일합니다. 먼저 턴에 남은 기록에서 자동 신호를 읽어 점수를 매기고, 채점 모델을 켜 두었으면
주 대화 자리에 올라와 있는 모델에 질문, 단계, 최종 답을 보여 주고 점수를 받습니다.
점수는 피드백 테이블에 출처를 달리해 덧붙이고, 그 답의 표본은 후보로 둡니다. 사용자가 다시
말하기 시작하면 거기서 멈추고, 남은 답은 다음 쉬는 시간에 봅니다.
"""

import logging
import uuid
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, Protocol

from sqlalchemy.ext.asyncio import AsyncSession

from harness.engines.errors import EngineError
from harness.engines.profile import ModelProfile
from harness.engines.profile_loader import load_profile_or_default
from harness.judging.trace_judge import JudgeStep, JudgeVerdict, TraceJudge
from harness.prompts.loader import load_piece
from scheduler.gpu.manager import ServerState
from scheduler.jobs.auto_score.facts import build_turn_facts
from scheduler.jobs.ports import JobContext
from scheduler.jobs.trial_engine import EngineFactory
from shared.config.settings import AutoScoreSettings
from shared.db.engine import SessionFactory, session_scope
from shared.db.repositories.auto_score_read_repository import AutoScoreReadRepository, ToolStep
from shared.db.repositories.export_read_repository import ExportReadRepository
from shared.db.repositories.feedback_repository import FeedbackRepository
from shared.db.repositories.models_repository import ModelsRepository
from shared.db.repositories.settings_repository import SettingsRepository
from shared.db.tables.conversations import MessageRow
from shared.db.tables.feedback import FeedbackEventRow
from shared.domain.auto_score import (
    AUTO_CHANNEL,
    JUDGE_DEFAULT,
    JUDGE_SETTING_KEY,
    AutoScoreStep,
    AutoSignal,
    combined_score,
    detect_signals,
    signal_score,
)
from shared.domain.feedback import (
    COLLECTION_SETTING_KEY,
    FeedbackKind,
    ScoreOrigin,
)
from shared.domain.jobs import JobKind, JobStatus
from shared.feedback.sample_sync import SampleSynchronizer

logger = logging.getLogger(__name__)

# 채점 모델로 쓰는 자리. 사용자의 말에 답하는 주 대화 모델입니다.
JUDGE_SLOT = "chat_main"
_JUDGE_PROMPT_PIECE = "trace_judge"
_JUDGE_PROMPT_VERSION = "v1"

# 단계가 시작될 때의 전체 진행 정도.
_STEP_PROGRESS: dict[AutoScoreStep, float] = {
    AutoScoreStep.SIGNALS: 0.0,
    AutoScoreStep.JUDGE: 0.5,
}


class ChatServers(Protocol):
    """띄워 둔 추론 서버의 상태를 알려 주는 것. GPU 관리자가 맡습니다."""

    def states(self) -> dict[str, ServerState]:
        """띄워 둔 서버의 자리 이름과 상태."""
        ...

    def loaded_model_id(self, slot: str) -> str | None:
        """자리의 서버에 올라와 있는 모델의 번호. 서버가 없으면 None."""
        ...


@dataclass(frozen=True)
class _JudgeTarget:
    """
    채점에 쓸 추론 서버.

    @param base_url: 서버의 주소
    @param profile: 올라와 있는 모델의 프로필
    @param model_alias: 서버에 올린 모델의 별칭
    """

    base_url: str
    profile: ModelProfile
    model_alias: str


@dataclass(frozen=True)
class _Material:
    """
    채점 모델에 보여 줄 답 하나.

    @param message_id: 답의 번호
    @param question: 사용자가 한 말
    @param answer: 최종 답
    @param steps: 턴에서 한 도구 호출
    """

    message_id: uuid.UUID
    question: str
    answer: str
    steps: tuple[JudgeStep, ...]


@dataclass
class _Tally:
    """
    작업 한 번에 한 일의 수.

    @param scored: 자동 신호로 점수를 매긴 답의 수
    @param judged: 채점 모델이 점수를 매긴 답의 수
    @param unreadable: 채점 모델의 답을 읽지 못한 답의 수
    @param stopped_by: 도중에 멈춘 까닭의 부호. 끝까지 했으면 None
    """

    scored: int = 0
    judged: int = 0
    unreadable: int = 0
    stopped_by: str | None = None

    def as_result(self) -> dict[str, Any]:
        """작업에 남길 결과로 바꿉니다."""
        return {
            "scored": self.scored,
            "judged": self.judged,
            "unreadable": self.unreadable,
            "stopped_by": self.stopped_by,
        }


async def reads_collection(session: AsyncSession, *, default: bool) -> bool:
    """
    평가와 학습 데이터를 모으도록 켜 두었는지 읽습니다(TR-13).

    @param session: DB 세션
    @param default: 사용자가 정한 적이 없을 때의 값(환경변수에서 읽은 값)
    """
    value = await SettingsRepository(session).get(COLLECTION_SETTING_KEY)
    return value if isinstance(value, bool) else default


async def reads_judge_enabled(session: AsyncSession) -> bool:
    """채점 모델을 쓰도록 켜 두었는지 읽습니다. 정한 적이 없으면 쓰지 않습니다."""
    value = await SettingsRepository(session).get(JUDGE_SETTING_KEY)
    return value if isinstance(value, bool) else JUDGE_DEFAULT


def judge_server_is_ready(servers: ChatServers) -> bool:
    """채점에 쓸 주 대화 모델이 올라와 요청을 받을 수 있는지 봅니다."""
    return servers.states().get(JUDGE_SLOT) is ServerState.READY


def _judge_steps(steps: Sequence[ToolStep]) -> tuple[JudgeStep, ...]:
    """턴에서 한 도구 호출을 채점 모델에 보여 줄 단계로 바꿉니다."""
    return tuple(
        JudgeStep(title=step.title, outcome=step.outcome, summary=step.result_summary)
        for step in steps
    )


def _known_signals(row: FeedbackEventRow) -> tuple[AutoSignal, ...]:
    """자동 점수의 줄에 적힌 신호 가운데 아는 것만 내줍니다."""
    known = {signal.value for signal in AutoSignal}
    return tuple(AutoSignal(value) for value in row.signals if value in known)


class AutoScoreHandler:
    """
    자동 점수 작업의 처리기.

    @param session_factory: DB 세션을 만드는 공장
    @param servers: 띄워 둔 추론 서버의 상태를 알려 주는 GPU 관리자
    @param engine_factory: 추론 서버에 붙는 엔진을 여는 함수
    @param judge_base_url: 채점에 쓰는 주 대화 자리의 추론 서버 주소
    @param settings: 한 번에 보는 수와 "다시 물음"으로 치는 시간
    @param collection_default: 사용자가 정한 적이 없을 때 학습 데이터를 모을지(환경변수에서 읽은 값)
    @param sample_sync: 점수가 바뀐 답의 학습 표본을 맞추는 일
    @param now: 지금 시각(UTC)을 주는 함수
    """

    kind = JobKind.AUTO_SCORE

    def __init__(
        self,
        *,
        session_factory: SessionFactory,
        servers: ChatServers,
        engine_factory: EngineFactory,
        judge_base_url: str,
        settings: AutoScoreSettings,
        collection_default: bool,
        sample_sync: SampleSynchronizer | None = None,
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._session_factory = session_factory
        self._servers = servers
        self._engine_factory = engine_factory
        self._judge_base_url = judge_base_url
        self._settings = settings
        self._collection_default = collection_default
        self._sample_sync = sample_sync if sample_sync is not None else SampleSynchronizer()
        self._now = now

    async def run(self, job: JobContext) -> dict[str, Any] | None:
        """
        평가가 없는 답에 자동 점수를 매깁니다.

        @param job: 작업의 손잡이
        @returns 작업에 남길 결과(점수를 매긴 수, 채점한 수, 멈춘 까닭)
        """
        tally = _Tally()
        started_at = self._now()

        # 수집을 꺼 두었으면 아무것도 매기지 않습니다(TR-13).
        async with session_scope(self._session_factory) as session:
            collects = await reads_collection(session, default=self._collection_default)
            judge_enabled = await reads_judge_enabled(session)
        if not collects:
            tally.stopped_by = "collection_off"
            return tally.as_result()

        # 1) 자동 신호로 점수를 매깁니다.
        await job.enter_step(
            AutoScoreStep.SIGNALS.value, progress=_STEP_PROGRESS[AutoScoreStep.SIGNALS]
        )
        await self._score_signals(job, tally, started_at)

        # 2) 켜 두었으면 채점 모델에도 보입니다.
        should_judge = judge_enabled and tally.stopped_by is None
        if should_judge:
            await job.enter_step(
                AutoScoreStep.JUDGE.value, progress=_STEP_PROGRESS[AutoScoreStep.JUDGE]
            )
            await self._judge(job, tally, started_at)

        logger.info(
            "자동 점수를 매겼습니다: 신호 %d개, 채점 %d개, 읽지 못함 %d개",
            tally.scored,
            tally.judged,
            tally.unreadable,
        )
        return tally.as_result()

    async def on_unfinished(
        self, job: JobContext, status: JobStatus, error_code: str | None
    ) -> None:
        """
        끝까지 하지 못했을 때의 뒷정리. 답마다 따로 저장하므로 되돌릴 것이 없습니다.

        @param job: 작업의 손잡이
        @param status: 끝난 상태(실패, 취소)
        @param error_code: 실패한 이유의 부호
        """
        logger.info("자동 점수 작업이 끝까지 가지 못했습니다: %s", status.value)

    # ── 자동 신호 ───────────────────────────────────────────

    async def _score_signals(self, job: JobContext, tally: _Tally, started_at: datetime) -> None:
        """점수가 없는 답을 한 묶음씩 읽어 자동 신호의 점수를 남깁니다."""
        while True:
            job.raise_if_cancelled()
            if await self._user_returned(started_at):
                tally.stopped_by = "user_active"
                return

            # 사용자가 이어서 말할 시간이 지난 답만 봅니다.
            settled_before = self._now() - timedelta(seconds=self._settings.reask_seconds)
            async with session_scope(self._session_factory) as session:
                answers = await AutoScoreReadRepository(session).unscored_answers(
                    before=settled_before, limit=self._settings.batch_size
                )
                if not answers:
                    return
                await self._leave_signal_scores(session, answers)
            tally.scored += len(answers)
            await job.report_progress(_STEP_PROGRESS[AutoScoreStep.SIGNALS])

    async def _leave_signal_scores(
        self, session: AsyncSession, answers: Sequence[MessageRow]
    ) -> None:
        """답 한 묶음의 턴 기록을 한 번에 읽어, 답마다 자동 신호의 점수를 덧붙이고 표본을 맞춥니다."""
        # 1) 턴에 남은 기록을 한 번씩에 읽습니다.
        reader = AutoScoreReadRepository(session)
        turns = [(answer.conversation_id, answer.turn_index) for answer in answers]
        questions = await ExportReadRepository(session).turn_questions(turns)
        follow_ups = await reader.follow_ups(turns)
        runs = await reader.turn_runs(turns)
        steps = await reader.tool_steps([run.turn_id for run in runs.values()])
        external_turns = await reader.turns_with_external(turns)

        # 2) 답마다 신호를 읽어 점수를 남깁니다.
        feedback = FeedbackRepository(session)
        for answer in answers:
            turn = (answer.conversation_id, answer.turn_index)
            run = runs.get(turn)
            facts = build_turn_facts(
                question=questions.get(turn, ""),
                answered_at=answer.created_at,
                answer_content=answer.content,
                follow_up=follow_ups.get(turn),
                run=run,
                steps=steps.get(run.turn_id, []) if run is not None else [],
                reask_seconds=self._settings.reask_seconds,
            )
            signals = detect_signals(facts)
            await feedback.add(
                FeedbackEventRow(
                    conversation_id=answer.conversation_id,
                    turn_index=answer.turn_index,
                    message_id=answer.id,
                    kind=FeedbackKind.RATING.value,
                    score=signal_score(signals),
                    origin=ScoreOrigin.AUTO_SIGNAL.value,
                    corrected_text=None,
                    reason_tags=[],
                    channel=AUTO_CHANNEL,
                    needs_review=turn in external_turns,
                    signals=[signal.value for signal in signals],
                )
            )
            await self._sample_sync.sync(session, answer)

    # ── 채점 모델 ───────────────────────────────────────────

    async def _judge(self, job: JobContext, tally: _Tally, started_at: datetime) -> None:
        """채점 모델이 아직 보지 않은 답을 한 묶음 채점합니다."""
        target = await self._judge_target()
        if target is None:
            tally.stopped_by = "judge_not_ready"
            await job.log("주 대화 모델이 올라와 있지 않아 채점을 건너뜁니다.")
            return

        materials = await self._read_materials()
        if not materials:
            return

        prompt = load_piece(_JUDGE_PROMPT_PIECE, _JUDGE_PROMPT_VERSION)
        async with self._engine_factory(
            target.base_url, target.profile, target.model_alias
        ) as engine:
            judge = TraceJudge(
                engine=engine, prompt=prompt, max_tokens=self._settings.judge_max_tokens
            )
            for index, material in enumerate(materials, start=1):
                job.raise_if_cancelled()
                # 사용자가 다시 말하기 시작하면 모델을 내어 줍니다.
                if await self._user_returned(started_at):
                    tally.stopped_by = "user_active"
                    return
                try:
                    verdict = await judge.judge(
                        question=material.question, steps=material.steps, answer=material.answer
                    )
                except EngineError:
                    logger.warning("채점하는 중에 추론 서버가 답하지 못해 멈춥니다")
                    tally.stopped_by = "judge_engine_error"
                    return

                await self._leave_judge_score(material.message_id, verdict, tally)
                await job.report_progress(_judge_progress(index, len(materials)))

    async def _judge_target(self) -> _JudgeTarget | None:
        """주 대화 자리에 올라와 있는 모델을 찾습니다. 요청을 받을 수 없으면 None입니다."""
        if not judge_server_is_ready(self._servers):
            return None
        model_alias = self._servers.loaded_model_id(JUDGE_SLOT)
        if model_alias is None:
            return None

        try:
            model_id = uuid.UUID(model_alias)
        except ValueError:
            return None
        async with session_scope(self._session_factory) as session:
            profile_ids = await ModelsRepository(session).get_profile_ids([model_id])
        profile = load_profile_or_default(profile_ids.get(model_id))
        return _JudgeTarget(base_url=self._judge_base_url, profile=profile, model_alias=model_alias)

    async def _read_materials(self) -> list[_Material]:
        """채점 모델에 보일 답과, 그 턴의 질문과 단계를 읽습니다."""
        async with session_scope(self._session_factory) as session:
            reader = AutoScoreReadRepository(session)
            answers = await reader.unjudged_answers(limit=self._settings.judge_batch_size)
            turns = [(answer.conversation_id, answer.turn_index) for answer in answers]
            questions = await ExportReadRepository(session).turn_questions(turns)
            runs = await reader.turn_runs(turns)
            steps = await reader.tool_steps([run.turn_id for run in runs.values()])

        materials: list[_Material] = []
        for answer in answers:
            turn = (answer.conversation_id, answer.turn_index)
            run = runs.get(turn)
            turn_steps = steps.get(run.turn_id, []) if run is not None else []
            materials.append(
                _Material(
                    message_id=answer.id,
                    question=questions.get(turn, ""),
                    answer=answer.plain_text,
                    steps=_judge_steps(turn_steps),
                )
            )
        return materials

    async def _leave_judge_score(
        self, message_id: uuid.UUID, verdict: JudgeVerdict | None, tally: _Tally
    ) -> None:
        """
        채점 모델의 판정을 답에 남기고 표본을 맞춥니다.

        @param message_id: 답의 번호
        @param verdict: 판정. 모델의 답을 읽지 못했으면 None
        @param tally: 한 일의 수. 여기에 더합니다.
        """
        async with session_scope(self._session_factory) as session:
            answer = await session.get(MessageRow, message_id)
            feedback = FeedbackRepository(session)
            earlier = await feedback.latest_auto_for_message(message_id)
            # 채점하는 사이에 대화를 지웠거나 모은 기록을 지웠으면 남기지 않습니다.
            if answer is None or earlier is None:
                return
            # 그사이 사용자가 평가를 남겼으면 그것이 우선합니다.
            if await feedback.latest_for_message(message_id) is not None:
                return

            signals = _known_signals(earlier)
            row = FeedbackEventRow(
                conversation_id=answer.conversation_id,
                turn_index=answer.turn_index,
                message_id=answer.id,
                kind=FeedbackKind.RATING.value,
                corrected_text=None,
                reason_tags=[],
                channel=AUTO_CHANNEL,
                needs_review=earlier.needs_review,
            )
            if verdict is None:
                # 읽지 못한 답은 표시만 해 두어, 다음에 다시 채점하지 않게 합니다.
                row.origin = ScoreOrigin.AUTO_SIGNAL.value
                row.score = earlier.score
                row.signals = [*earlier.signals, AutoSignal.JUDGE_UNREADABLE.value]
                tally.unreadable += 1
            else:
                row.origin = ScoreOrigin.JUDGE.value
                row.score = combined_score(signals, verdict.score)
                row.signals = list(earlier.signals)
                row.judge_reason = verdict.reason or None
                tally.judged += 1
            await feedback.add(row)
            await self._sample_sync.sync(session, answer)

    # ── 공통 ───────────────────────────────────────────────

    async def _user_returned(self, started_at: datetime) -> bool:
        """작업을 시작한 뒤에 새 대화가 오갔는지 봅니다."""
        async with session_scope(self._session_factory) as session:
            latest = await AutoScoreReadRepository(session).latest_message_at()
        return latest is not None and latest > started_at


def _judge_progress(done: int, total: int) -> float:
    """채점한 수를 전체 진행 정도로 바꿉니다."""
    start = _STEP_PROGRESS[AutoScoreStep.JUDGE]
    if total <= 0:
        return 1.0
    return start + (1.0 - start) * (done / total)
