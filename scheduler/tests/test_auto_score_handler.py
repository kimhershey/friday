"""
@file test_auto_score_handler.py
@description 자동 점수 처리기가 평가가 없는 답에 자동 신호와 채점 모델의 점수를 남기고 표본을 후보로 두는지, 쉬는 시간에만 작업을 넣는지 실제 PostgreSQL로 확인합니다(TR-10).
@module scheduler.tests.test_auto_score_handler

작업 실행기를 거쳐 돌립니다. 추론 서버는 가짜로, 엔진은 대본대로 답하는 엔진으로 바꿔 끼웁니다.
"""

import contextlib
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncEngine

from harness.engines.errors import EngineUnavailableError
from harness.engines.ports import ChatEngine
from harness.engines.profile import ModelProfile
from harness.engines.scripted import Script, ScriptedEngine, text_script
from harness.messages import (
    Message,
    MessageMeta,
    Source,
    Trust,
    assistant_message,
    tool_message,
    user_message,
)
from scheduler.gpu.manager import ServerState
from scheduler.jobs.auto_score.handler import JUDGE_SLOT, AutoScoreHandler
from scheduler.jobs.auto_score.planner import AutoScorePlanner
from scheduler.jobs.runner import JobRunner
from shared.config.settings import AutoScoreSettings, JobQueueSettings
from shared.db.engine import SessionFactory, create_session_factory, session_scope
from shared.db.repositories.jobs_repository import JobsRepository
from shared.db.repositories.settings_repository import SettingsRepository
from shared.db.tables.conversations import ConversationRow, MessageRow, TurnTraceRow
from shared.db.tables.feedback import FeedbackEventRow, TrainingSampleRow
from shared.db.tables.jobs import JobRow
from shared.db.tables.settings import SettingRow
from shared.db.tables.tools import ToolExecutionRow
from shared.domain.auto_score import JUDGE_SETTING_KEY
from shared.domain.feedback import COLLECTION_SETTING_KEY
from shared.domain.jobs import JobKind, JobStatus

pytestmark = pytest.mark.db

_JUDGE_URL = "http://127.0.0.1:8101"
_MODEL_ID = "4f1f8f2e-7b0f-4d43-9d9c-2a1d6c9f0a11"
_TURN_SPAN = 10
_SETTINGS = AutoScoreSettings(
    tick_seconds=60,
    quiet_seconds=600,
    reask_seconds=300,
    batch_size=2,
    judge_batch_size=10,
    _env_file=None,
)


def _ago(**duration: float) -> datetime:
    """지금보다 얼마 앞선 시각."""
    return datetime.now(UTC) - timedelta(**duration)


class _Servers:
    """추론 서버의 상태를 알려 주는 가짜 GPU 관리자."""

    def __init__(self) -> None:
        self.ready = True

    def states(self) -> dict[str, ServerState]:
        return {JUDGE_SLOT: ServerState.READY} if self.ready else {}

    def loaded_model_id(self, slot: str) -> str | None:
        return _MODEL_ID if self.ready and slot == JUDGE_SLOT else None


class _Rig:
    """처리기와 가짜 준비물을 한데 묶은 시험대."""

    def __init__(self, session_factory: SessionFactory) -> None:
        self.session_factory = session_factory
        self.servers = _Servers()
        self.scripts: list[Script] = []
        self.opened: list[tuple[str, str, str]] = []
        self.engine: ScriptedEngine | None = None
        self.on_open: Callable[[], Awaitable[None]] | None = None
        handler = AutoScoreHandler(
            session_factory=session_factory,
            servers=self.servers,
            engine_factory=self._open_engine,
            judge_base_url=_JUDGE_URL,
            settings=_SETTINGS,
            collection_default=True,
        )
        self.runner = JobRunner(
            session_factory=session_factory,
            handlers=[handler],
            settings=JobQueueSettings(poll_seconds=0.01, heartbeat_seconds=30, _env_file=None),
        )
        self.planner = AutoScorePlanner(
            session_factory=session_factory,
            servers=self.servers,
            settings=_SETTINGS,
            collection_default=True,
        )

    @contextlib.asynccontextmanager
    async def _open_engine(
        self, base_url: str, profile: ModelProfile, model_alias: str
    ) -> AsyncIterator[ChatEngine]:
        self.opened.append((base_url, profile.id, model_alias))
        if self.on_open is not None:
            await self.on_open()
        self.engine = ScriptedEngine(profile, self.scripts)
        yield self.engine

    async def add_conversation(self, *, recorded: bool = True) -> uuid.UUID:
        async with session_scope(self.session_factory) as session:
            row = ConversationRow(recorded=recorded)
            session.add(row)
            await session.flush()
            return row.id

    async def add_turn(
        self,
        conversation_id: uuid.UUID,
        turn_index: int,
        question: str,
        answer: str,
        *,
        at: datetime | None = None,
        question_source: Source = Source.SCREEN,
        was_interrupted: bool = False,
        external: str | None = None,
        tools: tuple[tuple[str, str, str | None], ...] = (),
        trace: dict[str, Any] | None = None,
        stop_reason: str | None = None,
        outcome: str = "completed",
    ) -> uuid.UUID:
        """
        턴 하나(질문과 답)와 그 실행 기록을 넣습니다.

        @param at: 답한 시각. 주지 않으면 한 시간 전
        @param external: 밖에서 읽은 글. 주면 믿지 않는 도구 결과로 턴에 넣습니다.
        @param tools: 턴에서 한 도구 호출의 (이름, 끝난 모양, 결과의 요약)
        @param trace: 하네스의 실행 기록에 넣을 값
        @returns: 답(마지막 assistant 메시지)의 번호
        """
        answered_at = at if at is not None else _ago(hours=1)
        messages: list[Message] = [user_message(question, source=question_source)]
        if external is not None:
            messages.append(tool_message("c1", external, trust=Trust.UNTRUSTED))
        messages.append(
            assistant_message(answer, meta=MessageMeta(was_interrupted=was_interrupted))
        )
        turn_id = uuid.uuid4().hex
        async with session_scope(self.session_factory) as session:
            rows = [
                MessageRow(
                    conversation_id=conversation_id,
                    position=turn_index * _TURN_SPAN + offset,
                    turn_index=turn_index,
                    role=message.role.value,
                    source=message.source.value,
                    trust=message.trust.value,
                    plain_text=message.plain_text,
                    content=message.model_dump(mode="json"),
                    created_at=answered_at,
                )
                for offset, message in enumerate(messages)
            ]
            session.add_all(rows)
            session.add(
                TurnTraceRow(
                    turn_id=turn_id,
                    conversation_id=conversation_id,
                    slot="chat_main",
                    spec_label="chat_main@1",
                    profile_id="gemma-4",
                    mode="screen_chat",
                    outcome=outcome,
                    stop_reason=stop_reason,
                    duration_ms=1200,
                    trace=trace or {},
                    started_at=answered_at,
                    turn_index=turn_index,
                )
            )
            for offset, (title, tool_outcome, summary) in enumerate(tools):
                session.add(
                    ToolExecutionRow(
                        turn_id=turn_id,
                        conversation_id=conversation_id,
                        tool_name="open_app",
                        title=title,
                        location="backend",
                        base_grade=1,
                        grade=1,
                        request_channel="screen",
                        outcome=tool_outcome,
                        result_summary=summary,
                        created_at=answered_at + timedelta(milliseconds=offset),
                    )
                )
            await session.flush()
            return rows[-1].id

    async def add_user_rating(self, conversation_id: uuid.UUID, message_id: uuid.UUID) -> None:
        """사용자가 그 답에 "좋음"을 남긴 것으로 해 둡니다."""
        async with session_scope(self.session_factory) as session:
            session.add(
                FeedbackEventRow(
                    conversation_id=conversation_id,
                    turn_index=0,
                    message_id=message_id,
                    kind="rating",
                    score=1.0,
                    origin="user_rating",
                    reason_tags=[],
                    channel="screen",
                )
            )

    async def set_setting(self, key: str, value: bool) -> None:
        async with session_scope(self.session_factory) as session:
            await SettingsRepository(session).set(key, value)

    async def run_job(self) -> JobRow:
        """작업을 하나 넣고 끝까지 돌린 뒤 그 작업을 내줍니다."""
        async with session_scope(self.session_factory) as session:
            job = await JobsRepository(session).create(JobKind.AUTO_SCORE, {})
            job_id = job.id
        assert await self.runner.run_once() is True
        async with session_scope(self.session_factory) as session:
            finished = await JobsRepository(session).get(job_id)
            assert finished is not None
            return finished

    async def scores(self, message_id: uuid.UUID) -> list[FeedbackEventRow]:
        """답 하나에 남은 줄을 남긴 순서로 내줍니다."""
        async with session_scope(self.session_factory) as session:
            statement = (
                select(FeedbackEventRow)
                .where(FeedbackEventRow.message_id == message_id)
                .order_by(FeedbackEventRow.sequence)
            )
            return list((await session.execute(statement)).scalars().all())

    async def sample(self, message_id: uuid.UUID) -> TrainingSampleRow | None:
        async with session_scope(self.session_factory) as session:
            statement = select(TrainingSampleRow).where(TrainingSampleRow.message_id == message_id)
            return (await session.execute(statement)).scalar_one_or_none()

    async def job_count(self) -> int:
        async with session_scope(self.session_factory) as session:
            return len(await JobsRepository(session).list_recent(kind=JobKind.AUTO_SCORE))


@pytest.fixture
async def rig(db_engine: AsyncEngine) -> AsyncIterator[_Rig]:
    session_factory = create_session_factory(db_engine)
    # 점수가 없는 답을 대화를 가리지 않고 찾으므로, 다른 테스트가 남긴 것을 치우고 시작합니다.
    async with session_scope(session_factory) as session:
        for table in (
            JobRow,
            FeedbackEventRow,
            TrainingSampleRow,
            TurnTraceRow,
            ToolExecutionRow,
            ConversationRow,
            SettingRow,
        ):
            await session.execute(delete(table))
    yield _Rig(session_factory)


# ── 자동 신호 ──────────────────────────────────────────────


async def test_a_plain_answer_gets_a_signal_score_and_becomes_a_candidate(rig: _Rig) -> None:
    conversation_id = await rig.add_conversation()
    answer_id = await rig.add_turn(conversation_id, 0, "수도가 어디야", "서울입니다.")

    job = await rig.run_job()

    assert job.status == JobStatus.SUCCEEDED.value
    assert job.result == {"scored": 1, "judged": 0, "unreadable": 0, "stopped_by": None}
    [row] = await rig.scores(answer_id)
    assert (row.kind, row.origin, row.channel) == ("rating", "auto_signal", "auto")
    assert row.score == 0.7
    assert row.signals == ["not_reasked"]
    assert row.needs_review is False
    # 자동 점수만으로는 표본이 확정되지 않습니다.
    sample = await rig.sample(answer_id)
    assert sample is not None
    assert (sample.status, sample.decided_by, sample.score) == ("candidate", "auto", 0.7)


async def test_asking_again_right_after_lowers_the_score(rig: _Rig) -> None:
    conversation_id = await rig.add_conversation()
    first = await rig.add_turn(
        conversation_id, 0, "서울 날씨 알려 줘", "부산은 맑습니다.", at=_ago(minutes=30)
    )
    second = await rig.add_turn(
        conversation_id, 1, "서울 날씨 알려 달라고", "서울은 흐립니다.", at=_ago(minutes=29)
    )

    await rig.run_job()

    assert (await rig.scores(first))[0].signals == ["reasked"]
    assert (await rig.scores(first))[0].score == 0.3
    assert (await rig.scores(second))[0].signals == ["not_reasked"]


async def test_a_follow_up_long_after_the_answer_is_not_asking_again(rig: _Rig) -> None:
    conversation_id = await rig.add_conversation()
    first = await rig.add_turn(
        conversation_id, 0, "서울 날씨 알려 줘", "서울은 맑습니다.", at=_ago(hours=5)
    )
    await rig.add_turn(
        conversation_id, 1, "서울 날씨 알려 줘", "서울은 흐립니다.", at=_ago(hours=1)
    )

    await rig.run_job()

    assert (await rig.scores(first))[0].signals == ["not_reasked"]


async def test_cutting_in_and_speaking_again_is_read_from_the_cut_answer(rig: _Rig) -> None:
    conversation_id = await rig.add_conversation()
    first = await rig.add_turn(
        conversation_id,
        0,
        "회의록 요약해 줘",
        "회의는 세 가지 안건으로",
        at=_ago(minutes=30),
        was_interrupted=True,
    )
    await rig.add_turn(
        conversation_id,
        1,
        "짧게 세 줄로만",
        "네, 세 줄로 줄였습니다.",
        at=_ago(minutes=29),
        question_source=Source.VOICE,
    )

    await rig.run_job()

    assert (await rig.scores(first))[0].signals == ["interrupted"]


async def test_tool_outcomes_become_signals(rig: _Rig) -> None:
    conversation_id = await rig.add_conversation()
    done = await rig.add_turn(
        conversation_id,
        0,
        "메모장 열어 줘",
        "메모장을 열었습니다.",
        tools=(("앱 열기", "succeeded", "메모장을 열었습니다."),),
    )
    denied = await rig.add_turn(
        conversation_id,
        1,
        "다운로드 폴더 비워 줘",
        "지우지 않았습니다.",
        tools=(("파일 지우기", "denied", None),),
    )
    malformed = await rig.add_turn(
        conversation_id,
        2,
        "볼륨 줄여 줘",
        "볼륨을 줄였습니다.",
        tools=(("볼륨 바꾸기", "succeeded", None),),
        trace={"model_calls": [{"discarded": True}, {"discarded": False}], "language_retries": 0},
    )
    foreign = await rig.add_turn(
        conversation_id,
        3,
        "안녕",
        "안녕하세요.",
        # 다른 나라 글자 때문에 다시 부른 것은 형식 오류가 아닙니다.
        trace={"model_calls": [{"discarded": True}, {"discarded": False}], "language_retries": 1},
    )

    await rig.run_job()

    assert (await rig.scores(done))[0].signals == ["not_reasked", "task_done"]
    assert (await rig.scores(done))[0].score == 0.8
    assert (await rig.scores(denied))[0].signals == ["approval_denied", "not_reasked"]
    assert (await rig.scores(malformed))[0].signals == ["format_error", "not_reasked"]
    assert (await rig.scores(foreign))[0].signals == ["not_reasked"]


async def test_turns_that_read_outside_text_are_marked_for_review(rig: _Rig) -> None:
    conversation_id = await rig.add_conversation()
    answer_id = await rig.add_turn(
        conversation_id, 0, "이 기사 요약해 줘", "요약입니다.", external="기사 본문"
    )

    await rig.run_job()

    assert (await rig.scores(answer_id))[0].needs_review is True
    sample = await rig.sample(answer_id)
    assert sample is not None and sample.needs_review is True


async def test_only_settled_unrated_recorded_answers_are_scored(rig: _Rig) -> None:
    recorded = await rig.add_conversation()
    hidden = await rig.add_conversation(recorded=False)
    rated = await rig.add_turn(recorded, 0, "질문 하나", "답 하나")
    await rig.add_user_rating(recorded, rated)
    fresh = await rig.add_turn(recorded, 1, "질문 둘", "답 둘", at=_ago(seconds=30))
    private = await rig.add_turn(hidden, 0, "질문 셋", "답 셋")
    old = await rig.add_turn(recorded, 2, "질문 넷", "답 넷", at=_ago(hours=2))

    job = await rig.run_job()

    assert job.result is not None and job.result["scored"] == 1
    assert [row.origin for row in await rig.scores(rated)] == ["user_rating"]
    assert await rig.scores(fresh) == []
    assert await rig.scores(private) == []
    assert len(await rig.scores(old)) == 1


async def test_every_batch_is_scored_until_none_is_left(rig: _Rig) -> None:
    conversation_id = await rig.add_conversation()
    answers = [
        await rig.add_turn(conversation_id, index, f"질문 {index}", f"답 {index}", at=_ago(hours=9))
        for index in range(5)
    ]

    job = await rig.run_job()

    # 한 번에 두 개씩 읽어도 다섯 개를 모두 매깁니다.
    assert job.result is not None and job.result["scored"] == 5
    assert all([len(await rig.scores(answer)) == 1 for answer in answers])


async def test_nothing_is_scored_while_collection_is_off(rig: _Rig) -> None:
    conversation_id = await rig.add_conversation()
    answer_id = await rig.add_turn(conversation_id, 0, "수도가 어디야", "서울입니다.")
    await rig.set_setting(COLLECTION_SETTING_KEY, False)

    job = await rig.run_job()

    assert job.result is not None and job.result["stopped_by"] == "collection_off"
    assert await rig.scores(answer_id) == []


# ── 채점 모델 ──────────────────────────────────────────────


async def test_the_judge_is_not_asked_until_it_is_turned_on(rig: _Rig) -> None:
    conversation_id = await rig.add_conversation()
    await rig.add_turn(conversation_id, 0, "수도가 어디야", "서울입니다.")

    await rig.run_job()

    assert rig.opened == []


async def test_the_judge_score_is_mixed_with_the_signals_and_stays_a_candidate(rig: _Rig) -> None:
    conversation_id = await rig.add_conversation()
    answer_id = await rig.add_turn(
        conversation_id,
        0,
        "메모장 열어 줘",
        "메모장을 열었습니다.",
        tools=(("앱 열기", "succeeded", "메모장을 열었습니다."),),
    )
    await rig.set_setting(JUDGE_SETTING_KEY, True)
    rig.scripts = [text_script('{"score": 0.92, "reason": "시킨 일을 끝냈다"}')]

    job = await rig.run_job()

    assert job.result == {"scored": 1, "judged": 1, "unreadable": 0, "stopped_by": None}
    # 주 대화 자리에 올라와 있는 모델에 그 모델의 별칭으로 묻습니다.
    assert rig.opened == [(_JUDGE_URL, "default", _MODEL_ID)]
    assert rig.engine is not None
    material = rig.engine.requests[0].messages[1].plain_text
    assert "메모장 열어 줘" in material
    assert "1. 앱 열기 (succeeded): 메모장을 열었습니다." in material

    signal_row, judge_row = await rig.scores(answer_id)
    assert signal_row.origin == "auto_signal"
    assert (judge_row.origin, judge_row.score) == ("judge", 0.86)
    assert judge_row.signals == ["not_reasked", "task_done"]
    assert judge_row.judge_reason == "시킨 일을 끝냈다"
    sample = await rig.sample(answer_id)
    assert sample is not None
    assert (sample.status, sample.decided_by, sample.score) == ("candidate", "auto", 0.86)


async def test_an_unreadable_judge_reply_is_marked_and_not_asked_again(rig: _Rig) -> None:
    conversation_id = await rig.add_conversation()
    answer_id = await rig.add_turn(conversation_id, 0, "수도가 어디야", "서울입니다.")
    await rig.set_setting(JUDGE_SETTING_KEY, True)
    rig.scripts = [text_script("잘 모르겠습니다.")]

    first = await rig.run_job()
    second = await rig.run_job()

    assert first.result is not None and first.result["unreadable"] == 1
    # 두 번째에는 채점 모델에 묻지 않습니다(대본이 하나뿐이라 물으면 테스트가 깨집니다).
    assert second.result == {"scored": 0, "judged": 0, "unreadable": 0, "stopped_by": None}
    rows = await rig.scores(answer_id)
    assert [row.origin for row in rows] == ["auto_signal", "auto_signal"]
    assert rows[-1].signals == ["not_reasked", "judge_unreadable"]
    assert rows[-1].score == 0.7


async def test_judging_stops_when_the_engine_fails_and_resumes_later(rig: _Rig) -> None:
    conversation_id = await rig.add_conversation()
    first = await rig.add_turn(conversation_id, 0, "질문 하나", "답 하나", at=_ago(hours=3))
    second = await rig.add_turn(conversation_id, 1, "질문 둘", "답 둘", at=_ago(hours=2))
    await rig.set_setting(JUDGE_SETTING_KEY, True)
    rig.scripts = [text_script('{"score": 0.5}'), EngineUnavailableError("서버가 없습니다")]

    job = await rig.run_job()

    assert job.status == JobStatus.SUCCEEDED.value
    assert job.result == {
        "scored": 2,
        "judged": 1,
        "unreadable": 0,
        "stopped_by": "judge_engine_error",
    }
    assert [row.origin for row in await rig.scores(first)] == ["auto_signal", "judge"]
    assert [row.origin for row in await rig.scores(second)] == ["auto_signal"]

    # 다음 쉬는 시간에는 남은 답만 채점합니다.
    rig.scripts = [text_script('{"score": 1.0, "reason": "좋다"}')]
    again = await rig.run_job()

    assert again.result is not None and again.result["judged"] == 1
    assert [row.origin for row in await rig.scores(second)] == ["auto_signal", "judge"]


async def test_judging_is_skipped_while_the_chat_model_is_not_loaded(rig: _Rig) -> None:
    conversation_id = await rig.add_conversation()
    answer_id = await rig.add_turn(conversation_id, 0, "수도가 어디야", "서울입니다.")
    await rig.set_setting(JUDGE_SETTING_KEY, True)
    rig.servers.ready = False

    job = await rig.run_job()

    assert job.result is not None and job.result["stopped_by"] == "judge_not_ready"
    assert rig.opened == []
    assert [row.origin for row in await rig.scores(answer_id)] == ["auto_signal"]


async def test_judging_stops_when_the_user_starts_talking_again(rig: _Rig) -> None:
    conversation_id = await rig.add_conversation()
    answer_id = await rig.add_turn(conversation_id, 0, "수도가 어디야", "서울입니다.")
    await rig.set_setting(JUDGE_SETTING_KEY, True)
    rig.scripts = [text_script('{"score": 0.9}')]

    async def user_speaks() -> None:
        await rig.add_turn(conversation_id, 1, "하나 더 물어볼게", "네.", at=datetime.now(UTC))

    rig.on_open = user_speaks

    job = await rig.run_job()

    assert job.result is not None and job.result["stopped_by"] == "user_active"
    assert rig.engine is not None and rig.engine.requests == []
    assert [row.origin for row in await rig.scores(answer_id)] == ["auto_signal"]


async def test_samples_the_user_already_decided_are_not_judged(rig: _Rig) -> None:
    conversation_id = await rig.add_conversation()
    answer_id = await rig.add_turn(conversation_id, 0, "수도가 어디야", "서울입니다.")
    await rig.run_job()
    # 사용자가 검토 화면에서 확정했습니다.
    async with session_scope(rig.session_factory) as session:
        statement = select(TrainingSampleRow).where(TrainingSampleRow.message_id == answer_id)
        sample = (await session.execute(statement)).scalar_one()
        sample.status = "confirmed"
        sample.decided_by = "user"
    await rig.set_setting(JUDGE_SETTING_KEY, True)

    job = await rig.run_job()

    assert job.result is not None and job.result["judged"] == 0
    kept = await rig.sample(answer_id)
    assert kept is not None and (kept.status, kept.score) == ("confirmed", 0.7)


# ── 쉬는 시간에 작업 넣기 ──────────────────────────────────────


async def test_a_job_is_queued_once_the_conversation_has_gone_quiet(rig: _Rig) -> None:
    conversation_id = await rig.add_conversation()
    await rig.add_turn(conversation_id, 0, "수도가 어디야", "서울입니다.", at=_ago(minutes=20))

    job_id = await rig.planner.tick()
    again = await rig.planner.tick()

    assert job_id is not None
    # 앞선 작업이 끝나기 전에는 또 넣지 않습니다.
    assert again is None
    assert await rig.job_count() == 1


async def test_no_job_is_queued_while_the_user_is_talking(rig: _Rig) -> None:
    conversation_id = await rig.add_conversation()
    await rig.add_turn(conversation_id, 0, "오래된 질문", "오래된 답", at=_ago(hours=3))
    await rig.add_turn(conversation_id, 1, "방금 한 질문", "방금 한 답", at=_ago(minutes=2))

    assert await rig.planner.tick() is None


async def test_no_job_is_queued_without_work_or_while_collection_is_off(rig: _Rig) -> None:
    # 대화가 하나도 없음
    assert await rig.planner.tick() is None

    conversation_id = await rig.add_conversation()
    answer_id = await rig.add_turn(conversation_id, 0, "질문", "답", at=_ago(minutes=20))
    await rig.set_setting(COLLECTION_SETTING_KEY, False)
    # 수집을 꺼 둠
    assert await rig.planner.tick() is None

    await rig.set_setting(COLLECTION_SETTING_KEY, True)
    await rig.add_user_rating(conversation_id, answer_id)
    # 사용자가 이미 평가를 남김
    assert await rig.planner.tick() is None


async def test_judge_work_is_queued_only_when_the_judge_can_run(rig: _Rig) -> None:
    conversation_id = await rig.add_conversation()
    await rig.add_turn(conversation_id, 0, "질문", "답", at=_ago(minutes=20))
    await rig.run_job()

    # 채점 모델을 꺼 둠: 자동 신호의 점수가 이미 있으므로 할 일이 없습니다.
    assert await rig.planner.tick() is None

    await rig.set_setting(JUDGE_SETTING_KEY, True)
    rig.servers.ready = False
    # 주 대화 모델이 올라와 있지 않음
    assert await rig.planner.tick() is None

    rig.servers.ready = True
    assert await rig.planner.tick() is not None


async def test_the_planner_waits_after_a_job_that_got_nothing_done(rig: _Rig) -> None:
    conversation_id = await rig.add_conversation()
    await rig.add_turn(conversation_id, 0, "질문", "답", at=_ago(minutes=20))
    await rig.run_job()
    await rig.set_setting(JUDGE_SETTING_KEY, True)
    rig.scripts = [EngineUnavailableError("서버가 없습니다")]
    stuck = await rig.run_job()

    assert stuck.result is not None and stuck.result["stopped_by"] == "judge_engine_error"
    # 방금 아무것도 하지 못했으므로, 조용한 시간만큼 지나기 전에는 다시 넣지 않습니다.
    assert await rig.planner.tick() is None
