"""
@file briefing_phrases.py
@description service 계층 — 브리핑에서 말할 글(인사, 날씨, 오늘 할 일)을 만듭니다(PRO-03).
@module backend.app.services.briefing_phrases

모델 없이 정해 둔 틀로 만듭니다. 그래서 추론 엔진이 아직 뜨지 않았어도 켤 때 바로 말할 수 있습니다.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime

from backend.app.ports.weather import WeatherNow

# 오늘 할 일을 이름까지 말하는 최대 건수. 넘으면 나머지는 건수만 말합니다.
_LISTED_TASKS = 3
# 이 확률(%) 이상이면 비나 눈이 올 확률을 말합니다.
_RAIN_WORTH_SAYING = 30

# WMO 날씨 코드(Open-Meteo의 weather_code)를 말로 옮깁니다.
_WEATHER_WORDS: dict[int, str] = {
    0: "맑음",
    1: "대체로 맑음",
    2: "구름 조금",
    3: "흐림",
    45: "안개",
    48: "서리 안개",
    51: "약한 이슬비",
    53: "이슬비",
    55: "강한 이슬비",
    56: "어는 이슬비",
    57: "어는 이슬비",
    61: "약한 비",
    63: "비",
    65: "강한 비",
    66: "어는 비",
    67: "어는 비",
    71: "약한 눈",
    73: "눈",
    75: "많은 눈",
    77: "싸락눈",
    80: "약한 소나기",
    81: "소나기",
    82: "강한 소나기",
    85: "약한 소낙눈",
    86: "소낙눈",
    95: "뇌우",
    96: "우박을 동반한 뇌우",
    99: "우박을 동반한 뇌우",
}


@dataclass(frozen=True)
class TodayTask:
    """
    오늘 남은 예약 하나.

    @param title: 예약의 이름
    @param at: 울리거나 수행할 시각(사용자의 시간대)
    """

    title: str
    at: datetime


def greeting(hour: int) -> str:
    """
    시간대에 맞는 인사를 고릅니다.

    @param hour: 사용자의 시간대로 본 지금 시(0~23)
    @returns: 5시~11시는 아침, 12시~17시는 오후, 나머지는 저녁의 인사
    """
    if 5 <= hour < 12:
        return "좋은 아침입니다."
    if 12 <= hour < 18:
        return "좋은 오후입니다."
    return "좋은 저녁입니다."


def weather_words(code: int) -> str:
    """WMO 날씨 코드를 말로 옮깁니다. 모르는 코드면 "알 수 없는 날씨"."""
    return _WEATHER_WORDS.get(code, "알 수 없는 날씨")


def _has_final_consonant(word: str) -> bool:
    """낱말의 끝 글자에 받침이 있는지 봅니다. 한글이 아니면 받침이 없는 것으로 봅니다."""
    last = word.rstrip()[-1:] if word.strip() else ""
    if not last or not "가" <= last <= "힣":
        return False
    return (ord(last) - ord("가")) % 28 != 0


def _topic(word: str) -> str:
    """낱말에 알맞은 주제 조사(은/는)를 붙입니다."""
    return f"{word}{'은' if _has_final_consonant(word) else '는'}"


def _degrees(value: float) -> str:
    """기온을 말로 옮깁니다(반올림한 정수, 영하는 "영하")."""
    rounded = round(value)
    if rounded < 0:
        return f"영하 {-rounded}도"
    return f"{rounded}도"


def weather_sentence(place: str, weather: WeatherNow) -> str:
    """
    지금 날씨를 한두 문장으로 만듭니다.

    @param place: 사용자가 정한 지역의 이름(예: 서울)
    @param weather: 지금 날씨와 오늘의 예보
    @returns: 예) "지금 서울은 3도, 맑음입니다. 오늘 최고 6도, 최저 영하 1도입니다."
    """
    sentences = [
        f"지금 {_topic(place)} {_degrees(weather.temperature)}, {weather_words(weather.code)}입니다."
    ]
    if weather.high is not None and weather.low is not None:
        sentences.append(f"오늘 최고 {_degrees(weather.high)}, 최저 {_degrees(weather.low)}입니다.")
    if weather.rain_chance is not None and weather.rain_chance >= _RAIN_WORTH_SAYING:
        sentences.append(f"비나 눈이 올 확률은 {weather.rain_chance}%입니다.")
    return " ".join(sentences)


def place_not_found(place: str) -> str:
    """정한 지역을 찾지 못했을 때 말할 글."""
    return f"날씨는 지역 '{place}'을 찾지 못해 알려 드리지 못했습니다. 지역을 다시 정해 주십시오."


def spoken_time(at: datetime) -> str:
    """
    시각을 말로 옮깁니다.

    @returns: 예) "오전 9시", "오후 2시 30분", "낮 12시", "밤 12시"
    """
    hour, minute = at.hour, at.minute
    if hour == 0:
        head = "밤 12시"
    elif hour == 12:
        head = "낮 12시"
    elif hour < 12:
        head = f"오전 {hour}시"
    else:
        head = f"오후 {hour - 12}시"
    return f"{head} {minute}분" if minute else head


def tasks_sentence(tasks: Sequence[TodayTask]) -> str | None:
    """
    오늘 남은 할 일을 말할 글로 만듭니다.

    @param tasks: 오늘 남은 예약(시각 순)
    @returns: 할 일이 없으면 None. 예) "오늘 할 일은 2건입니다. 오후 2시 회의, 오후 6시 운동."
    """
    if not tasks:
        return None
    listed = [f"{spoken_time(task.at)} {task.title}" for task in tasks[:_LISTED_TASKS]]
    rest = len(tasks) - len(listed)
    body = ", ".join(listed)
    if rest > 0:
        body += f", 그리고 {rest}건이 더 있습니다"
    return f"오늘 할 일은 {len(tasks)}건입니다. {body}."
