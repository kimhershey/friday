"""
@file schedule_phrases.py
@description 도메인 계산 — "내일 7시", "10분 뒤", "평일 매일 7시" 같은 한국어 시간 표현을 예약의 때로 읽습니다(SC-01).
@module shared.domain.schedule_phrases

모델에 맡기지 않고 규칙으로 읽습니다. 같은 말은 늘 같은 때로 읽히고, 읽지 못한 말은 None으로 알려
도구가 되묻게 합니다. 오전과 오후를 말하지 않은 시각을 읽는 규칙은 `_resolve_hour`에 있습니다.
"""

import re
from dataclasses import dataclass, replace
from datetime import date, datetime, time, timedelta

from shared.domain.schedules import (
    SATURDAY,
    WEEKEND,
    Repeat,
    ScheduleTime,
)

_HALF_DAY_HOURS = 12
_DAYS_IN_WEEK = 7
_HALF_HOUR_MINUTES = 30
# 오전과 오후를 말하지 않았을 때, 이 시각까지는 오후로 읽습니다("내일 3시에 회의" → 15시).
_AFTERNOON_UNTIL_HOUR = 5

# ── 수를 적는 말 ─────────────────────────────────────────

_NATIVE_HOURS = {
    "열한": 11,
    "열두": 12,
    "열": 10,
    "한": 1,
    "두": 2,
    "세": 3,
    "네": 4,
    "다섯": 5,
    "여섯": 6,
    "일곱": 7,
    "여덟": 8,
    "아홉": 9,
}
_NATIVE_HOUR = re.compile(r"(열한|열두|열|한|두|세|네|다섯|여섯|일곱|여덟|아홉)\s*(?=시)")
_SINO_DIGITS = {"일": 1, "이": 2, "삼": 3, "사": 4, "오": 5, "육": 6, "칠": 7, "팔": 8, "구": 9}
_SINO_NUMBER = re.compile(
    r"(?<![가-힣])([일이삼사오육칠팔구]?십[일이삼사오육칠팔구]?|[일이삼사오육칠팔구])\s*(?=분|초)"
)
_NATIVE_DAYS = {"하루": 1, "이틀": 2, "사흘": 3, "나흘": 4, "닷새": 5, "엿새": 6, "이레": 7}
_NATIVE_DAY = re.compile("|".join(_NATIVE_DAYS))

# ── 때를 적는 말 ─────────────────────────────────────────

_LATER = r"(?:뒤|후|있다가|이따가|이따|지나서|지나면)"
_RELATIVE = re.compile(
    rf"(?:(?P<hours>\d+)\s*시간(?:\s*(?P<half>반))?)?\s*(?:(?P<minutes>\d+)\s*분)?\s*(?:(?P<seconds>\d+)\s*초)?\s*{_LATER}"
)
_HALF_HOUR_LATER = re.compile(rf"반\s*시간\s*{_LATER}")
_DAYS_LATER = re.compile(rf"(?P<days>\d+)\s*일\s*{_LATER}")
_WEEKS_LATER = re.compile(rf"(?P<weeks>\d+)\s*주(?:일)?\s*{_LATER}")

_CLOCK = re.compile(
    r"(?P<hour>\d{1,2})\s*시(?!간)\s*(?:(?P<minute>\d{1,2})\s*분|(?P<half>반))?"
    r"\s*(?:(?P<second>\d{1,2})\s*초)?"
)
_COLON_CLOCK = re.compile(r"(?<!\d)(?P<hour>\d{1,2}):(?P<minute>\d{2})(?!\d)")
_MONTH_DAY = re.compile(r"(?P<month>\d{1,2})\s*월\s*(?P<day>\d{1,2})\s*일")
_DAY_OF_MONTH = re.compile(
    r"(?<![\d월])\s*(?P<day>\d{1,2})\s*일(?!\s*(?:뒤|후|있다가|이따|지나|마다|간|동안))"
)

_WEEKDAY_LETTERS = "월화수목금토일"
_WEEKDAY_NAME = re.compile(r"([월화수목금토일])\s*(?:요일|욜)")
_WEEKDAY_RUN = re.compile(
    r"(?<![가-힣])([월화수목금토일](?:\s*[,·]?\s*[월화수목금토일])+)(?![가-힣]*요일)"
)

_DAY_WORDS = (("내일모레", 2), ("모레", 2), ("글피", 3), ("내일", 1), ("오늘", 0))

_MORNING_WORDS = ("오전", "아침", "새벽")
_NIGHT_WORD = "밤"
_AFTERNOON_WORDS = ("오후", "저녁", "낮")


@dataclass(frozen=True)
class _Clock:
    """말에서 읽은 시각. 오전과 오후가 정해지지 않았으면 is_fixed가 False입니다."""

    hour: int
    minute: int
    is_fixed: bool
    # 자정이나 "밤 12시"처럼 그날이 끝나는 때를 가리켜 날짜를 하루 넘겨야 하는지
    is_next_day: bool = False
    second: int = 0

    @property
    def minute_and_second(self) -> tuple[int, int]:
        """분과 초."""
        return (self.minute, self.second)


def to_digits(text: str) -> str:
    """
    한글로 적은 수(일곱 시, 십오 분, 이틀)를 숫자로 바꿉니다.

    @param text: 사용자가 말한 글
    @returns: 시, 분, 초, 날 앞의 수를 숫자로 바꾼 글
    """

    def sino(match: re.Match[str]) -> str:
        word = match.group(1)
        if "십" not in word:
            return str(_SINO_DIGITS[word])
        tens, _, ones = word.partition("십")
        value = _SINO_DIGITS.get(tens, 1) * 10 + _SINO_DIGITS.get(ones, 0)
        return str(value)

    text = _NATIVE_HOUR.sub(lambda match: str(_NATIVE_HOURS[match.group(1)]), text)
    text = _SINO_NUMBER.sub(sino, text)
    return _NATIVE_DAY.sub(lambda match: f"{_NATIVE_DAYS[match.group(0)]}일", text)


def _read_relative(text: str) -> timedelta | None:
    """ "10분 뒤", "1시간 반 후" 같은 말에서 지금부터의 시간을 읽습니다."""
    if _HALF_HOUR_LATER.search(text):
        return timedelta(minutes=_HALF_HOUR_MINUTES)
    for match in _RELATIVE.finditer(text):
        hours = int(match.group("hours") or 0)
        minutes = int(match.group("minutes") or 0)
        seconds = int(match.group("seconds") or 0)
        if match.group("half"):
            minutes += _HALF_HOUR_MINUTES
        delta = timedelta(hours=hours, minutes=minutes, seconds=seconds)
        if delta > timedelta(0):
            return delta
    return None


def _read_weekdays(text: str) -> tuple[int, ...]:
    """말에 든 요일을 읽습니다. "월요일", "월욜", "월수금"을 받습니다."""
    days = {_WEEKDAY_LETTERS.index(letter) for letter in _WEEKDAY_NAME.findall(text)}
    for run in _WEEKDAY_RUN.findall(text):
        days.update(_WEEKDAY_LETTERS.index(letter) for letter in run if letter in _WEEKDAY_LETTERS)
    return tuple(sorted(days))


def _read_repeat(text: str) -> tuple[Repeat, tuple[int, ...]]:
    """되풀이되는 방식과 요일을 읽습니다. 되풀이한다는 말이 없으면 한 번입니다."""
    is_every = "매주" in text or "마다" in text or "매일" in text
    if "평일" in text:
        return Repeat.WEEKDAYS, ()
    if "주말" in text and is_every:
        return Repeat.WEEKLY, WEEKEND
    weekdays = _read_weekdays(text)
    if weekdays and ("매주" in text or "마다" in text):
        return Repeat.WEEKLY, weekdays
    if "매일" in text or "날마다" in text or "하루도 빠짐없이" in text:
        return Repeat.DAILY, ()
    return Repeat.ONCE, ()


def _read_clock(text: str) -> _Clock | None:
    """말에서 시각을 읽습니다. 오전과 오후를 가리키는 말이 있으면 24시간으로 정합니다."""
    if "정오" in text:
        return _Clock(hour=12, minute=0, is_fixed=True)
    if "자정" in text:
        return _Clock(hour=0, minute=0, is_fixed=True, is_next_day=True)

    match = _COLON_CLOCK.search(text) or _CLOCK.search(text)
    if match is None:
        return None
    hour = int(match.group("hour"))
    groups = match.groupdict()
    minute = _HALF_HOUR_MINUTES if groups.get("half") else int(groups.get("minute") or 0)
    second = int(groups.get("second") or 0)
    if hour > 24 or minute > 59 or second > 59:
        return None
    clock = _clock_of(hour, minute, text)
    return replace(clock, second=second)


def _clock_of(hour: int, minute: int, text: str) -> _Clock:
    """읽은 시와 분을, 오전과 오후를 가리키는 말에 따라 24시간으로 정합니다."""
    if hour == 24:
        return _Clock(hour=0, minute=minute, is_fixed=True, is_next_day=True)
    if hour > _HALF_DAY_HOURS or hour == 0:
        return _Clock(hour=hour, minute=minute, is_fixed=True)

    # 오전과 오후를 가리키는 말: 아침 7시, 저녁 8시, 밤 11시, 새벽 2시
    if any(word in text for word in _MORNING_WORDS):
        return _Clock(hour=hour % _HALF_DAY_HOURS, minute=minute, is_fixed=True)
    if any(word in text for word in _AFTERNOON_WORDS):
        return _Clock(hour=hour % _HALF_DAY_HOURS + _HALF_DAY_HOURS, minute=minute, is_fixed=True)
    if _NIGHT_WORD in text:
        return _night_clock(hour, minute)
    return _Clock(hour=hour, minute=minute, is_fixed=False)


def _night_clock(hour: int, minute: int) -> _Clock:
    """ "밤 N시"를 읽습니다. 밤 12시는 그날이 끝나는 자정, 밤 1~5시는 새벽, 그 밖은 저녁입니다."""
    if hour == _HALF_DAY_HOURS:
        return _Clock(hour=0, minute=minute, is_fixed=True, is_next_day=True)
    if hour <= _AFTERNOON_UNTIL_HOUR:
        return _Clock(hour=hour, minute=minute, is_fixed=True)
    return _Clock(hour=hour + _HALF_DAY_HOURS, minute=minute, is_fixed=True)


def _resolve_hour(clock: _Clock, *, prefer_morning: bool) -> int:
    """
    오전과 오후를 말하지 않은 시각을 날짜나 반복이 정해졌을 때 24시간으로 정합니다.

    깨우는 알람(prefer_morning)은 말한 그대로 오전으로 읽습니다("내일 5시에 깨워 줘" → 5시).
    그 밖에는 1~5시를 오후로 읽습니다("내일 3시에 회의" → 15시). 6~11시는 오전, 12시는 낮입니다.
    """
    if clock.is_fixed or clock.hour == _HALF_DAY_HOURS:
        return clock.hour
    if prefer_morning or clock.hour > _AFTERNOON_UNTIL_HOUR:
        return clock.hour
    return clock.hour + _HALF_DAY_HOURS


class _NoSuchDateError(ValueError):
    """달력에 없는 날짜를 말했을 때(2월 30일)."""


def _week_start(day: date) -> date:
    """그 주의 월요일."""
    return day - timedelta(days=day.weekday())


def _read_date(text: str, today: date) -> date | None:
    """말에서 날짜를 읽습니다. 날짜를 가리키는 말이 없으면 None, 없는 날짜를 말했으면 _NoSuchDateError입니다."""
    for word, offset in _DAY_WORDS:
        if word in text:
            return today + timedelta(days=offset)

    weeks = _WEEKS_LATER.search(text)
    if weeks is not None:
        return today + timedelta(weeks=int(weeks.group("weeks")))
    days = _DAYS_LATER.search(text)
    if days is not None:
        return today + timedelta(days=int(days.group("days")))

    month_day = _MONTH_DAY.search(text)
    if month_day is not None:
        return _this_or_next_year(int(month_day.group("month")), int(month_day.group("day")), today)

    weekdays = _read_weekdays(text)
    if weekdays:
        return _weekday_date(text, weekdays[0], today)
    if "주말" in text:
        return _weekday_date(text, SATURDAY, today)

    day_only = _DAY_OF_MONTH.search(text)
    if day_only is not None:
        return _this_or_next_month(int(day_only.group("day")), today)
    return None


def _weekday_date(text: str, weekday: int, today: date) -> date:
    """ "다음 주 월요일", "이번 주 금요일", "금요일"이 가리키는 날짜. 요일만 말하면 오늘을 포함해 가장 가까운 날입니다."""
    if "다음 주" in text or "다음주" in text or "담주" in text:
        return _week_start(today) + timedelta(days=_DAYS_IN_WEEK + weekday)
    if "이번 주" in text or "이번주" in text:
        return _week_start(today) + timedelta(days=weekday)
    return today + timedelta(days=(weekday - today.weekday()) % _DAYS_IN_WEEK)


def _this_or_next_year(month: int, day: int, today: date) -> date:
    """올해의 그 날짜. 이미 지났으면 내년입니다. 없는 날짜면 _NoSuchDateError를 냅니다."""
    for year in (today.year, today.year + 1):
        try:
            found = date(year, month, day)
        except ValueError:
            continue
        if found >= today:
            return found
    raise _NoSuchDateError


def _this_or_next_month(day: int, today: date) -> date:
    """이번 달의 그 날. 이미 지났으면 다음 달입니다. 없는 날짜면 _NoSuchDateError를 냅니다."""
    first_of_next = (today.replace(day=1) + timedelta(days=32)).replace(day=1)
    for year, month in ((today.year, today.month), (first_of_next.year, first_of_next.month)):
        try:
            found = date(year, month, day)
        except ValueError:
            continue
        if found >= today:
            return found
    raise _NoSuchDateError


def _nearest_future(clock: _Clock, now: datetime) -> datetime:
    """날짜도 오전·오후도 말하지 않은 시각: 지금부터 가장 먼저 오는 그 시각(오전이든 오후든)입니다."""
    hours = (
        [clock.hour]
        if clock.is_fixed
        else [clock.hour % _HALF_DAY_HOURS, clock.hour % _HALF_DAY_HOURS + _HALF_DAY_HOURS]
    )
    candidates = []
    for hour in hours:
        moment = now.replace(hour=hour, minute=clock.minute, second=clock.second, microsecond=0)
        if moment <= now:
            moment += timedelta(days=1)
        candidates.append(moment)
    return min(candidates)


def parse_time_phrase(
    text: str, now: datetime, *, prefer_morning: bool = False
) -> ScheduleTime | None:
    """
    한국어 시간 표현을 예약의 때로 읽습니다.

    @param text: 사용자가 말한 때(예: "내일 아침 7시", "10분 뒤", "매주 월요일 9시")
    @param now: 지금 시각. 사용자가 있는 곳의 시간대가 붙어 있어야 합니다.
    @param prefer_morning: 오전과 오후를 말하지 않은 1~5시를 오전으로 읽을지. 깨우는 알람에 씁니다.
    @returns: 읽은 때. 읽지 못했거나 이미 지난 때면 None
    """
    phrase = to_digits(text.strip())
    repeat, weekdays = _read_repeat(phrase)
    clock = _read_clock(phrase)

    # 되풀이되는 예약: 시각이 있어야 합니다.
    if repeat is not Repeat.ONCE:
        if clock is None:
            return None
        at = time(_resolve_hour(clock, prefer_morning=prefer_morning), *clock.minute_and_second)
        return ScheduleTime(repeat=repeat, at=at, weekdays=weekdays)

    # 지금부터 얼마 뒤: 초까지 그대로 셉니다.
    delta = _read_relative(phrase)
    if delta is not None and clock is None:
        moment = (now + delta).replace(microsecond=0)
        return ScheduleTime(repeat=Repeat.ONCE, at=moment.time(), on=moment.date())

    # 날짜: "2월 30일"처럼 없는 날짜는 읽지 못한 것으로 칩니다.
    today = now.date()
    try:
        day = _read_date(phrase, today)
    except _NoSuchDateError:
        return None
    if clock is None:
        # 날짜만 말했으면("3일 뒤") 지금과 같은 시각으로 읽습니다. "내일"처럼 시각이 빠진 말은 되묻습니다.
        is_offset = _DAYS_LATER.search(phrase) or _WEEKS_LATER.search(phrase)
        if day is None or not is_offset:
            return None
        return ScheduleTime(repeat=Repeat.ONCE, at=now.time().replace(microsecond=0), on=day)

    # 날짜를 말하지 않은 시각: 가장 먼저 오는 그 시각.
    if day is None:
        moment = _nearest_future(clock, now)
        return ScheduleTime(repeat=Repeat.ONCE, at=moment.time(), on=moment.date())

    return _once_on(day, clock, now, prefer_morning=prefer_morning)


def _once_on(
    day: date, clock: _Clock, now: datetime, *, prefer_morning: bool
) -> ScheduleTime | None:
    """날짜와 시각을 말한 한 번짜리 예약. 오늘의 지난 시각은 오후로 다시 읽어 보고, 그래도 지났으면 None입니다."""
    if clock.is_next_day:
        day += timedelta(days=1)
    hours = [_resolve_hour(clock, prefer_morning=prefer_morning)]
    if not clock.is_fixed and hours[0] < _HALF_DAY_HOURS:
        hours.append(hours[0] + _HALF_DAY_HOURS)
    for hour in hours:
        moment = datetime.combine(day, time(hour, *clock.minute_and_second), tzinfo=now.tzinfo)
        if moment > now:
            return ScheduleTime(repeat=Repeat.ONCE, at=moment.time().replace(tzinfo=None), on=day)
    return None


# ── 때를 말로 적기 ───────────────────────────────────────────


def say_clock(at: time) -> str:
    """
    시각을 말로 적습니다(예: "오전 7시", "오후 2시 40분", "낮 12시", "0시 30분").

    @param at: 시각
    @returns: 한국어로 적은 시각
    """
    # 시: 자정은 0시, 정오는 낮 12시로 적어 오전과 오후를 헷갈리지 않게 합니다.
    if at.hour == 0:
        words = ["0시"]
    elif at.hour == _HALF_DAY_HOURS:
        words = ["낮 12시"]
    elif at.hour < _HALF_DAY_HOURS:
        words = [f"오전 {at.hour}시"]
    else:
        words = [f"오후 {at.hour - _HALF_DAY_HOURS}시"]

    # 분과 초: 0이면 적지 않습니다.
    if at.minute:
        words.append(f"{at.minute}분")
    if at.second:
        words.append(f"{at.second}초")
    return " ".join(words)


def say_date(day: date) -> str:
    """날짜를 말로 적습니다(예: "12월 4일 금요일")."""
    return f"{day.month}월 {day.day}일 {_WEEKDAY_LETTERS[day.weekday()]}요일"


def say_moment(moment: datetime) -> str:
    """
    날짜와 시각을 말로 적습니다(예: "12월 4일 금요일 오전 7시").

    @param moment: 사용자가 있는 곳의 시간대로 바꾼 시각
    @returns: 한국어로 적은 날짜와 시각
    """
    return f"{say_date(moment.date())} {say_clock(moment.time())}"


def say_schedule_time(spec: ScheduleTime) -> str:
    """
    예약이 돌아오는 때를 말로 적습니다(예: "매일 오전 7시", "매주 월·수·금 오후 7시").

    @param spec: 예약이 돌아오는 때
    @returns: 한국어로 적은 때
    """
    clock = say_clock(spec.at)
    if spec.repeat is Repeat.ONCE:
        assert spec.on is not None  # noqa: S101
        return f"{say_date(spec.on)} {clock}"
    if spec.repeat is Repeat.DAILY:
        return f"매일 {clock}"
    if spec.repeat is Repeat.WEEKDAYS:
        return f"평일 {clock}"
    # 요일이 하나면 "월요일", 여럿이면 "월·수·금"으로 적습니다.
    if len(spec.weekdays) == 1:
        return f"매주 {_WEEKDAY_LETTERS[spec.weekdays[0]]}요일 {clock}"
    days = "·".join(_WEEKDAY_LETTERS[day] for day in spec.weekdays)
    return f"매주 {days} {clock}"
