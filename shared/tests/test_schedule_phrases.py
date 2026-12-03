"""
@file test_schedule_phrases.py
@description 한국어 시간 표현을 예약의 때로 읽는 규칙을 확인합니다(SC-01의 수용 기준: 30개 중 29개 이상).
@module shared.tests.test_schedule_phrases
"""

from datetime import date, datetime, time
from zoneinfo import ZoneInfo

import pytest

from shared.domain.schedule_phrases import (
    parse_time_phrase,
    say_clock,
    say_moment,
    say_schedule_time,
)
from shared.domain.schedules import Repeat, ScheduleTime

_SEOUL = ZoneInfo("Asia/Seoul")
# 2026년 12월 3일 목요일 오후 2시 30분 20초.
_NOW = datetime(2026, 12, 3, 14, 30, 20, tzinfo=_SEOUL)


def _once(
    year: int, month: int, day: int, hour: int, minute: int = 0, second: int = 0
) -> ScheduleTime:
    return ScheduleTime(
        repeat=Repeat.ONCE, at=time(hour, minute, second), on=date(year, month, day)
    )


def _daily(hour: int, minute: int = 0) -> ScheduleTime:
    return ScheduleTime(repeat=Repeat.DAILY, at=time(hour, minute))


def _weekdays(hour: int, minute: int = 0) -> ScheduleTime:
    return ScheduleTime(repeat=Repeat.WEEKDAYS, at=time(hour, minute))


def _weekly(days: tuple[int, ...], hour: int, minute: int = 0) -> ScheduleTime:
    return ScheduleTime(repeat=Repeat.WEEKLY, at=time(hour, minute), weekdays=days)


# SC-01의 수용 기준에 쓰는 표현들. 요구사항이 든 세 가지("내일 7시", "10분 뒤", "평일 매일")를 포함합니다.
_ACCEPTANCE: list[tuple[str, ScheduleTime]] = [
    # 지금부터 얼마 뒤
    ("10분 뒤", _once(2026, 12, 3, 14, 40, 20)),
    ("30분 후에", _once(2026, 12, 3, 15, 0, 20)),
    ("1시간 뒤", _once(2026, 12, 3, 15, 30, 20)),
    ("한 시간 반 뒤에", _once(2026, 12, 3, 16, 0, 20)),
    ("2시간 15분 후", _once(2026, 12, 3, 16, 45, 20)),
    ("30초 뒤", _once(2026, 12, 3, 14, 30, 50)),
    ("십오 분 있다가", _once(2026, 12, 3, 14, 45, 20)),
    ("반 시간 뒤", _once(2026, 12, 3, 15, 0, 20)),
    # 날짜와 시각
    ("내일 7시", _once(2026, 12, 4, 7)),
    ("내일 아침 7시 반", _once(2026, 12, 4, 7, 30)),
    ("내일 오후 3시", _once(2026, 12, 4, 15)),
    ("모레 저녁 8시", _once(2026, 12, 5, 20)),
    ("오늘 밤 11시", _once(2026, 12, 3, 23)),
    ("오늘 오후 4시", _once(2026, 12, 3, 16)),
    ("내일 새벽 2시", _once(2026, 12, 4, 2)),
    ("내일 정오", _once(2026, 12, 4, 12)),
    ("내일 19시 30분", _once(2026, 12, 4, 19, 30)),
    ("내일 7:30", _once(2026, 12, 4, 7, 30)),
    ("내일 일곱 시", _once(2026, 12, 4, 7)),
    ("다음 주 월요일 9시", _once(2026, 12, 7, 9)),
    ("이번 주 금요일 오후 6시", _once(2026, 12, 4, 18)),
    ("토요일 오전 10시", _once(2026, 12, 5, 10)),
    ("12월 25일 오전 8시", _once(2026, 12, 25, 8)),
    ("3일 뒤 오전 9시", _once(2026, 12, 6, 9)),
    # 되풀이
    ("매일 7시", _daily(7)),
    ("매일 밤 10시", _daily(22)),
    ("평일 매일 7시", _weekdays(7)),
    ("평일 아침 6시 반", _weekdays(6, 30)),
    ("매주 월요일 9시", _weekly((0,), 9)),
    ("매주 월수금 저녁 7시", _weekly((0, 2, 4), 19)),
    ("주말마다 오전 9시", _weekly((5, 6), 9)),
    ("일요일마다 오후 3시", _weekly((6,), 15)),
]


@pytest.mark.parametrize(("phrase", "expected"), _ACCEPTANCE)
def test_time_phrases_are_read(phrase: str, expected: ScheduleTime) -> None:
    assert parse_time_phrase(phrase, _NOW, prefer_morning=True) == expected


def test_there_are_at_least_thirty_acceptance_phrases() -> None:
    assert len(_ACCEPTANCE) >= 30
    assert len({phrase for phrase, _ in _ACCEPTANCE}) == len(_ACCEPTANCE)


# ── 오전과 오후를 말하지 않은 시각 ─────────────────────────────


def test_a_bare_time_means_the_first_one_to_come() -> None:
    # 오후 2시 30분에 "7시"는 저녁 7시, "2시"는 새벽 2시, "3시"는 오후 3시입니다.
    assert parse_time_phrase("7시", _NOW) == _once(2026, 12, 3, 19)
    assert parse_time_phrase("2시에", _NOW) == _once(2026, 12, 4, 2)
    assert parse_time_phrase("3시", _NOW) == _once(2026, 12, 3, 15)
    assert parse_time_phrase("12시", _NOW) == _once(2026, 12, 4, 0)
    assert parse_time_phrase("오전 7시", _NOW) == _once(2026, 12, 4, 7)


def test_small_hours_on_a_named_day_are_read_as_afternoon_unless_it_is_a_wake_up_alarm() -> None:
    assert parse_time_phrase("내일 3시", _NOW) == _once(2026, 12, 4, 15)
    assert parse_time_phrase("내일 3시", _NOW, prefer_morning=True) == _once(2026, 12, 4, 3)
    assert parse_time_phrase("내일 9시", _NOW) == _once(2026, 12, 4, 9)
    assert parse_time_phrase("내일 12시", _NOW) == _once(2026, 12, 4, 12)
    assert parse_time_phrase("매주 월요일 2시", _NOW) == _weekly((0,), 14)


def test_a_time_that_already_passed_today_is_read_as_the_afternoon_one() -> None:
    assert parse_time_phrase("오늘 7시", _NOW, prefer_morning=True) == _once(2026, 12, 3, 19)
    assert parse_time_phrase("오늘 9시 반", _NOW) == _once(2026, 12, 3, 21, 30)


def test_midnight_belongs_to_the_end_of_the_day() -> None:
    assert parse_time_phrase("오늘 자정", _NOW) == _once(2026, 12, 4, 0)
    assert parse_time_phrase("오늘 밤 12시", _NOW) == _once(2026, 12, 4, 0)
    assert parse_time_phrase("자정", _NOW) == _once(2026, 12, 4, 0)
    assert parse_time_phrase("밤 1시", _NOW) == _once(2026, 12, 4, 1)


# ── 날짜 ───────────────────────────────────────────────


def test_a_weekday_means_the_nearest_one_including_today() -> None:
    assert parse_time_phrase("목요일 저녁 6시", _NOW) == _once(2026, 12, 3, 18)
    assert parse_time_phrase("수요일 오전 9시", _NOW) == _once(2026, 12, 9, 9)
    assert parse_time_phrase("다음 주 목요일 오전 9시", _NOW) == _once(2026, 12, 10, 9)
    assert parse_time_phrase("이번 주말 오전 10시", _NOW) == _once(2026, 12, 5, 10)


def test_a_date_that_passed_this_year_means_next_year() -> None:
    assert parse_time_phrase("3월 1일 오전 9시", _NOW) == _once(2027, 3, 1, 9)
    assert parse_time_phrase("25일 오후 2시", _NOW) == _once(2026, 12, 25, 14)
    assert parse_time_phrase("1일 오전 9시", _NOW) == _once(2027, 1, 1, 9)


def test_days_and_weeks_from_now() -> None:
    assert parse_time_phrase("이틀 뒤 오전 8시", _NOW) == _once(2026, 12, 5, 8)
    assert parse_time_phrase("3일 뒤", _NOW) == _once(2026, 12, 6, 14, 30, 20)
    assert parse_time_phrase("2주 뒤 오전 10시", _NOW) == _once(2026, 12, 17, 10)
    assert parse_time_phrase("내일모레 오전 8시", _NOW) == _once(2026, 12, 5, 8)


# ── 읽지 못하는 말 ───────────────────────────────────────────


@pytest.mark.parametrize(
    "phrase",
    [
        "",
        "나중에",
        "내일",
        "매일",
        "평일마다",
        "오늘 오전 9시",
        "2월 30일 오전 9시",
        "25시",
        "7시 75분",
        "조만간 한번",
    ],
)
def test_phrases_without_a_usable_time_are_not_read(phrase: str) -> None:
    assert parse_time_phrase(phrase, _NOW) is None


def test_words_around_the_time_do_not_matter() -> None:
    assert parse_time_phrase("내일 아침 7시에 깨워 줘", _NOW, prefer_morning=True) == _once(
        2026, 12, 4, 7
    )
    assert parse_time_phrase("회의가 있으니 매주 월요일 9시에", _NOW) == _weekly((0,), 9)


# ── 때를 말로 적기 ───────────────────────────────────────────


@pytest.mark.parametrize(
    ("at", "expected"),
    [
        (time(7), "오전 7시"),
        (time(14, 40), "오후 2시 40분"),
        (time(14, 40, 20), "오후 2시 40분 20초"),
        (time(12), "낮 12시"),
        (time(0, 30), "0시 30분"),
        (time(23, 0, 5), "오후 11시 5초"),
    ],
)
def test_clock_times_are_written_in_words(at: time, expected: str) -> None:
    assert say_clock(at) == expected


def test_schedule_times_are_written_in_words() -> None:
    assert say_schedule_time(_once(2026, 12, 4, 7)) == "12월 4일 금요일 오전 7시"
    assert say_schedule_time(_daily(22)) == "매일 오후 10시"
    assert say_schedule_time(_weekdays(6, 30)) == "평일 오전 6시 30분"
    assert say_schedule_time(_weekly((0, 2, 4), 19)) == "매주 월·수·금 오후 7시"
    assert say_moment(datetime(2026, 12, 7, 9, tzinfo=_SEOUL)) == "12월 7일 월요일 오전 9시"


def test_what_is_written_can_be_read_back() -> None:
    # 도구가 알려 준 때를 모델이 그대로 다시 넣어도 같은 때로 읽혀야 합니다.
    for _, spec in _ACCEPTANCE:
        written = say_schedule_time(spec)
        assert parse_time_phrase(written, _NOW) == spec, written
