"""
@file test_schedule_tools.py
@description 알람과 예약 도구(SVC-BLT)의 등급, 승인 내용, 때를 읽은 결과와 돌려주는 글을 실제 PostgreSQL로 확인합니다(SC-01, SC-03, SC-04).
@module backend.tests.test_schedule_tools
"""

import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime, time
from typing import Any

import pytest
from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncEngine

from backend.app.schemas.schedules import ScheduleUpdateBody, ScheduleView
from backend.app.services.schedule_service import ScheduleService
from backend.app.services.tool_grading import decide_grade
from backend.app.tools.base import ToolContext, ToolError
from backend.app.tools.schedule_tools import (
    REASON_COMMAND,
    CreateScheduleTool,
    DeleteScheduleTool,
    ListSchedulesTool,
    UpdateScheduleTool,
)
from shared.db.engine import create_session_factory, session_scope
from shared.db.tables.schedules import ScheduleRow
from shared.domain.schedules import Repeat, ScheduleKind
from shared.domain.tools import PermissionGrade, RequestChannel, ToolGroup

pytestmark = pytest.mark.db

# 서울의 2026년 12월 3일 목요일 오후 2시 30분.
_NOW = datetime(2026, 12, 3, 5, 30, tzinfo=UTC)
_CONTEXT = ToolContext(turn_id="t1", conversation_id=None, channel=RequestChannel.VOICE, now=_NOW)
_MISSING_ID = "00000000-0000-0000-0000-000000000000"


async def _clear(db_engine: AsyncEngine) -> None:
    async with session_scope(create_session_factory(db_engine)) as session:
        await session.execute(delete(ScheduleRow))


@pytest.fixture(autouse=True)
async def clean_schedules(db_engine: AsyncEngine) -> AsyncIterator[None]:
    await _clear(db_engine)
    yield
    await _clear(db_engine)


@pytest.fixture
def service(db_engine: AsyncEngine) -> ScheduleService:
    return ScheduleService(
        session_factory=create_session_factory(db_engine),
        timezone="Asia/Seoul",
        max_count=5,
        now=lambda: _NOW,
    )


@pytest.fixture
def lister(service: ScheduleService) -> ListSchedulesTool:
    return ListSchedulesTool(schedules=service)


@pytest.fixture
def creator(service: ScheduleService) -> CreateScheduleTool:
    return CreateScheduleTool(schedules=service, now=lambda: _NOW)


@pytest.fixture
def updater(service: ScheduleService) -> UpdateScheduleTool:
    return UpdateScheduleTool(schedules=service, now=lambda: _NOW)


@pytest.fixture
def deleter(service: ScheduleService) -> DeleteScheduleTool:
    return DeleteScheduleTool(schedules=service)


async def _only(service: ScheduleService) -> ScheduleView:
    """하나뿐인 예약을 읽습니다."""
    items = (await service.list_schedules()).items
    assert len(items) == 1
    return items[0]


async def _make(creator: CreateScheduleTool, service: ScheduleService, **arguments: Any) -> str:
    """예약 하나를 만들고 번호를 돌려줍니다."""
    before = {item.id for item in (await service.list_schedules()).items}
    await creator.run(arguments, _CONTEXT)
    after = (await service.list_schedules()).items
    return next(str(item.id) for item in after if item.id not in before)


# ── 등록 항목과 등급 ─────────────────────────────────────────


def test_the_tools_are_registered_with_their_grades(
    lister: ListSchedulesTool,
    creator: CreateScheduleTool,
    updater: UpdateScheduleTool,
    deleter: DeleteScheduleTool,
) -> None:
    specs = [tool.spec for tool in (lister, creator, updater, deleter)]

    assert [(spec.name, spec.base_grade) for spec in specs] == [
        ("list_schedules", PermissionGrade.READ),
        ("create_schedule", PermissionGrade.LIGHT),
        ("update_schedule", PermissionGrade.LIGHT),
        ("delete_schedule", PermissionGrade.LIGHT),
    ]
    assert {spec.group for spec in specs} == {ToolGroup.SCHEDULES}
    # 사람이 없을 때는 보기만 됩니다. 예약이 다른 예약을 만들거나 지우지 못합니다.
    assert [spec.unattended_allowed for spec in specs] == [True, False, False, False]


@pytest.mark.parametrize(
    ("kind", "grade", "reasons"),
    [
        ("alarm", PermissionGrade.LIGHT, ()),
        ("reminder", PermissionGrade.LIGHT, ()),
        ("command", PermissionGrade.REVERSIBLE, (REASON_COMMAND,)),
    ],
)
def test_only_a_command_schedule_needs_approval(
    creator: CreateScheduleTool, kind: str, grade: PermissionGrade, reasons: tuple[str, ...]
) -> None:
    decided = decide_grade(
        creator, {"kind": kind, "when": "내일 7시"}, after_external_content=False
    )

    assert (decided.grade, decided.reasons) == (grade, reasons)


# ── 만들기 ───────────────────────────────────────────────


async def test_an_alarm_is_set_from_what_the_user_said(
    creator: CreateScheduleTool, service: ScheduleService
) -> None:
    output = await creator.run({"kind": "alarm", "when": "내일 아침 7시에"}, _CONTEXT)

    view = await _only(service)
    assert (view.kind, view.title, view.wakes_pc) == (ScheduleKind.ALARM, "알람", True)
    assert (view.when.repeat, view.when.at) == (Repeat.ONCE, time(7))
    assert view.next_run_at == datetime(2026, 12, 3, 22, tzinfo=UTC)
    # 읽은 때를 결과에 적어, 모델이 그대로 말하게 합니다.
    assert (
        output.text
        == f'알람 "알람"을(를) 맞췄습니다. 때: 12월 4일 금요일 오전 7시. 사용자에게는 이 때를 그대로 말해 주세요. '
        f"번호: {view.id}"
        " (바꾸거나 지울 때 쓰는 번호입니다. 사용자에게는 말하지 마세요.)"
    )
    assert output.summary == "12월 4일 금요일 오전 7시"
    assert not output.is_error


async def test_a_timer_counts_from_now(
    creator: CreateScheduleTool, service: ScheduleService
) -> None:
    await creator.run({"kind": "alarm", "when": "10분 뒤", "title": "타이머"}, _CONTEXT)

    view = await _only(service)
    assert view.title == "타이머"
    assert view.next_run_at == datetime(2026, 12, 3, 5, 40, tzinfo=UTC)


async def test_a_wake_up_alarm_keeps_the_hour_as_said_and_a_reminder_reads_it_as_afternoon(
    creator: CreateScheduleTool, service: ScheduleService
) -> None:
    await creator.run({"kind": "alarm", "when": "내일 5시"}, _CONTEXT)
    await creator.run({"kind": "reminder", "when": "내일 3시", "title": "회의"}, _CONTEXT)

    by_kind = {item.kind: item for item in (await service.list_schedules()).items}
    assert by_kind[ScheduleKind.ALARM].when.at == time(5)
    assert by_kind[ScheduleKind.REMINDER].when.at == time(15)
    assert by_kind[ScheduleKind.REMINDER].wakes_pc is False


async def test_a_repeating_reminder(creator: CreateScheduleTool, service: ScheduleService) -> None:
    output = await creator.run(
        {"kind": "reminder", "when": "매주 월요일 9시", "title": "회의"}, _CONTEXT
    )

    view = await _only(service)
    assert (view.when.repeat, view.when.weekdays, view.when.at) == (Repeat.WEEKLY, (0,), time(9))
    assert '알림 "회의"' in output.text
    assert "매주 월요일 오전 9시" in output.text


async def test_a_command_schedule_runs_with_lookups_only_until_the_user_raises_it(
    creator: CreateScheduleTool, service: ScheduleService
) -> None:
    arguments = {
        "kind": "command",
        "when": "매일 8시",
        "command": "오늘의 뉴스를 요약해 줘",
        "wake_pc": True,
    }

    summary = await creator.summarize(arguments)
    output = await creator.run(arguments, _CONTEXT)

    view = await _only(service)
    # 조회만 한다는 것과, 바꾸는 일이 필요하면 등급을 정해 다시 만들어야 한다는 것을 알리게 적어 둡니다.
    assert "조회만 합니다" in output.text
    assert "grade를 정해 다시 만들어야" in output.text
    assert (view.command, view.title) == ("오늘의 뉴스를 요약해 줘", "오늘의 뉴스를 요약해 줘")
    assert (view.unattended_grade, view.wakes_pc, view.shuts_down_after) == (0, True, False)
    assert (summary.title, summary.target) == ("명령 예약 만들기", "매일 오전 8시")
    assert summary.detail == "오늘의 뉴스를 요약해 줘"
    assert summary.impact is not None
    assert "사람이 없어도" in summary.impact
    assert "조회(0등급)만" in summary.impact


async def test_a_command_schedule_is_approved_with_the_grade_it_needs(
    creator: CreateScheduleTool, service: ScheduleService
) -> None:
    arguments = {
        "kind": "command",
        "when": "매일 8시",
        "command": r"C:\_check에 done.txt를 만들어 줘",
        "grade": 1,
    }

    summary = await creator.summarize(arguments)
    output = await creator.run(arguments, _CONTEXT)

    # 승인 창에 그 시각에 사람 없이 할 범위와, 넘으면 멈춘다는 것이 보입니다.
    assert summary.impact is not None
    assert "가벼운 변경(1등급)까지" in summary.impact
    assert "멈추고" in summary.impact
    # 승인하면 그 등급으로 저장합니다. 조회만 하는 예약이 아니므로 알림은 붙이지 않습니다.
    view = await _only(service)
    assert view.unattended_grade == 1
    assert "[알림]" not in output.text


@pytest.mark.parametrize(
    "arguments",
    [
        {"kind": "command", "when": "매일 8시", "command": "정리해 줘", "grade": 3},
        {"kind": "command", "when": "매일 8시", "command": "정리해 줘", "grade": "2"},
        {"kind": "alarm", "when": "내일 7시", "grade": 1},
    ],
)
async def test_a_grade_out_of_range_or_on_another_kind_is_refused(
    creator: CreateScheduleTool, service: ScheduleService, arguments: dict[str, object]
) -> None:
    with pytest.raises(ToolError):
        await creator.run(arguments, _CONTEXT)

    assert (await service.list_schedules()).items == []


async def test_the_approval_summary_tells_what_is_set_and_when(
    creator: CreateScheduleTool, service: ScheduleService
) -> None:
    summary = await creator.summarize({"kind": "reminder", "when": "평일 6시 반", "title": "운동"})

    assert (summary.title, summary.target) == ("알림 맞추기", "운동 · 평일 오전 6시 30분")
    # 요약은 아무것도 만들지 않습니다.
    assert (await service.list_schedules()).items == []


@pytest.mark.parametrize("when", ["나중에", "내일", "오늘 오전 9시", "2월 30일 오전 9시"])
async def test_a_time_that_cannot_be_read_is_asked_again(
    creator: CreateScheduleTool, service: ScheduleService, when: str
) -> None:
    with pytest.raises(ToolError) as raised:
        await creator.run({"kind": "alarm", "when": when}, _CONTEXT)

    assert f"'{when}'에서 앞으로 올 때를 읽지 못했습니다." in str(raised.value)
    assert "되물으세요" in str(raised.value)
    assert (await service.list_schedules()).items == []


@pytest.mark.parametrize(
    ("arguments", "message"),
    [
        ({"kind": "reminder", "when": "내일 9시"}, "title"),
        ({"kind": "command", "when": "매일 8시"}, "command"),
        ({"kind": "alarm", "when": "내일 7시", "command": "뉴스 요약"}, "command"),
    ],
)
async def test_values_a_kind_needs_are_asked_for(
    creator: CreateScheduleTool,
    service: ScheduleService,
    arguments: dict[str, Any],
    message: str,
) -> None:
    with pytest.raises(ToolError, match=message):
        await creator.run(arguments, _CONTEXT)
    with pytest.raises(ToolError, match=message):
        await creator.summarize(arguments)

    assert (await service.list_schedules()).items == []


async def test_the_limit_is_explained(creator: CreateScheduleTool) -> None:
    for _ in range(5):
        await creator.run({"kind": "alarm", "when": "매일 7시"}, _CONTEXT)

    with pytest.raises(ToolError, match="더 만들 수 없습니다"):
        await creator.run({"kind": "alarm", "when": "매일 7시"}, _CONTEXT)


# ── 보기 ───────────────────────────────────────────────


async def test_schedules_are_listed_with_numbers_and_next_times(
    creator: CreateScheduleTool, lister: ListSchedulesTool, service: ScheduleService
) -> None:
    alarm_id = await _make(creator, service, kind="alarm", when="매일 7시", title="기상")
    news_id = await _make(
        creator, service, kind="command", when="평일 8시", command="뉴스 요약해 줘"
    )
    await service.update_schedule(uuid.UUID(news_id), ScheduleUpdateBody(is_enabled=False))

    everything = await lister.run({}, _CONTEXT)
    alarms = await lister.run({"kind": "alarm"}, _CONTEXT)
    reminders = await lister.run({"kind": "reminder"}, _CONTEXT)

    assert everything.text.splitlines() == [
        f'- [{alarm_id}] 알람 "기상" · 매일 오전 7시 · 다음 12월 4일 금요일 오전 7시',
        f'- [{news_id}] 명령 예약 "뉴스 요약해 줘" · 평일 오전 8시 · 그 시각에 프라이데이가 할 일: 뉴스 요약해 줘 · 꺼짐',
    ]
    assert everything.summary == "2건"
    assert alarms.text.count("\n") == 0
    assert (reminders.text, reminders.summary) == ("맞춰 둔 것이 없습니다.", "0건")


# ── 고치기 ───────────────────────────────────────────────


async def test_the_time_of_an_alarm_is_changed(
    creator: CreateScheduleTool, updater: UpdateScheduleTool, service: ScheduleService
) -> None:
    schedule_id = await _make(creator, service, kind="alarm", when="매일 7시", title="기상")
    arguments = {"schedule_id": schedule_id, "when": "매일 8시 30분"}

    summary = await updater.summarize(arguments)
    output = await updater.run(arguments, _CONTEXT)

    view = await _only(service)
    assert view.when.at == time(8, 30)
    assert view.next_run_at == datetime(2026, 12, 3, 23, 30, tzinfo=UTC)
    assert (summary.target, summary.impact) == ('알람 "기상"', "때: 매일 오전 8시 30분")
    assert (
        output.text == '알람 "기상"을(를) 고쳤습니다. 때: 매일 오전 8시 30분. 지금 켜져 있습니다.'
    )


async def test_an_alarm_is_turned_off_and_renamed(
    creator: CreateScheduleTool, updater: UpdateScheduleTool, service: ScheduleService
) -> None:
    schedule_id = await _make(creator, service, kind="alarm", when="매일 7시")

    output = await updater.run(
        {"schedule_id": schedule_id, "enabled": False, "title": "주말 기상"}, _CONTEXT
    )

    view = await _only(service)
    assert (view.is_enabled, view.title, view.next_run_at) == (False, "주말 기상", None)
    assert output.summary == "이름: 주말 기상, 끄기"
    assert "지금 꺼져 있습니다" in output.text


async def test_changing_needs_something_to_change_and_an_existing_schedule(
    creator: CreateScheduleTool, updater: UpdateScheduleTool, service: ScheduleService
) -> None:
    schedule_id = await _make(creator, service, kind="alarm", when="매일 7시")

    with pytest.raises(ToolError, match="하나 이상"):
        await updater.run({"schedule_id": schedule_id}, _CONTEXT)
    with pytest.raises(ToolError, match="list_schedules"):
        await updater.run({"schedule_id": _MISSING_ID, "enabled": False}, _CONTEXT)
    with pytest.raises(ToolError, match="list_schedules"):
        await updater.summarize({"schedule_id": "번호 아님", "enabled": False})
    with pytest.raises(ToolError, match="읽지 못했습니다"):
        await updater.run({"schedule_id": schedule_id, "when": "언젠가"}, _CONTEXT)

    assert (await _only(service)).when.at == time(7)


# ── 지우기 ───────────────────────────────────────────────


async def test_a_schedule_is_deleted_after_telling_which_one(
    creator: CreateScheduleTool, deleter: DeleteScheduleTool, service: ScheduleService
) -> None:
    schedule_id = await _make(creator, service, kind="alarm", when="매일 7시", title="기상")

    summary = await deleter.summarize({"schedule_id": schedule_id})
    output = await deleter.run({"schedule_id": schedule_id}, _CONTEXT)

    assert summary.target == '알람 "기상" · 매일 오전 7시'
    assert output.text == (
        '알람 "기상"(매일 오전 7시)을(를) 지웠습니다. 지운 것 1건, 남은 것 0건(맞춰 둔 것이 이제 없습니다).'
    )
    assert output.summary == "1건 지움 · 남은 것 0건"
    assert (await service.list_schedules()).items == []
    with pytest.raises(ToolError, match="list_schedules"):
        await deleter.run({"schedule_id": schedule_id}, _CONTEXT)


async def test_deleting_one_of_several_tells_how_many_are_left(
    creator: CreateScheduleTool, deleter: DeleteScheduleTool, service: ScheduleService
) -> None:
    first_id = await _make(creator, service, kind="alarm", when="매일 7시", title="기상")
    await _make(creator, service, kind="reminder", when="내일 9시", title="회의")
    await _make(creator, service, kind="alarm", when="10분 뒤", title="타이머")

    output = await deleter.run({"schedule_id": first_id}, _CONTEXT)

    # 남은 것이 있으면 '모두 지웠다'고 말하지 못하게 결과가 못 박습니다.
    assert "지운 것 1건, 남은 것 2건" in output.text
    assert "'모두 지웠다'고 말하지 마세요" in output.text
    assert output.summary == "1건 지움 · 남은 것 2건"
    assert len((await service.list_schedules()).items) == 2


async def test_everything_is_deleted_at_once_when_asked_for_all(
    creator: CreateScheduleTool, deleter: DeleteScheduleTool, service: ScheduleService
) -> None:
    await _make(creator, service, kind="alarm", when="매일 7시", title="기상")
    await _make(creator, service, kind="reminder", when="내일 9시", title="회의")
    await _make(creator, service, kind="alarm", when="10분 뒤", title="타이머")

    summary = await deleter.summarize({"all": True})
    output = await deleter.run({"all": True}, _CONTEXT)

    assert summary.target == "맞춰 둔 것 전부(3건)"
    assert "지운 것 3건, 남은 것 0건" in output.text
    assert (await service.list_schedules()).items == []
    # 지울 것이 없을 때도 그렇다고 알립니다.
    assert (
        await deleter.run({"all": True}, _CONTEXT)
    ).text == "맞춰 둔 것이 없어 지울 것이 없습니다."


async def test_deleting_needs_a_number_or_all_but_not_both(
    creator: CreateScheduleTool, deleter: DeleteScheduleTool, service: ScheduleService
) -> None:
    schedule_id = await _make(creator, service, kind="alarm", when="매일 7시", title="기상")

    with pytest.raises(ToolError, match="all을 true로"):
        await deleter.run({}, _CONTEXT)
    with pytest.raises(ToolError, match="all을 true로"):
        await deleter.run({"schedule_id": schedule_id, "all": True}, _CONTEXT)

    assert len((await service.list_schedules()).items) == 1


# ── 요청한 말에 맞추기 ─────────────────────────────────────────


def test_asking_to_be_told_something_becomes_a_reminder(creator: CreateScheduleTool) -> None:
    request = "매주 월요일 9시에 회의라고 알려 줘"
    wrong = {
        "kind": "command",
        "when": "매주 월요일 9시",
        "command": "회의라고 알려 줘",
        "grade": 0,
    }

    fitted = creator.fit_to_request(wrong, request)

    assert fitted == {"kind": "reminder", "when": "매주 월요일 9시", "title": "회의"}
    # 알림이 되었으므로 승인을 받게 올리지 않습니다.
    assert creator.raise_grade(fitted) is None


def test_a_real_command_schedule_is_left_alone(creator: CreateScheduleTool) -> None:
    request = "평일 8시에 뉴스를 요약해서 알려 줘"
    command = {"kind": "command", "when": "평일 8시", "command": "뉴스를 요약해 줘"}

    assert creator.fit_to_request(command, request) == command


def test_a_past_day_in_the_request_is_sent_back(creator: CreateScheduleTool) -> None:
    # 모델이 "어제 3시"를 "오늘 3시"로 바꿔 넣어도, 요청의 말을 보고 돌려보냅니다.
    arguments = {"kind": "reminder", "when": "오늘 오후 3시", "title": "알림"}

    reason = creator.mismatch(arguments, "어제 3시에 알려 줘")

    assert reason is not None
    assert "어제" in reason
    assert "되물으세요" in reason
    assert creator.mismatch(arguments, "오늘 3시에 알려 줘") is None
