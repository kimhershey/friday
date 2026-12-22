"""
@file test_briefing.py
@description 켤 때의 브리핑(인사, 날씨, 오늘 할 일)과 브리핑 도구, 날씨 어댑터를 확인합니다(PRO-03).
@module backend.tests.test_briefing
"""

from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest

from backend.app.adapters.open_meteo_weather import OpenMeteoWeather
from backend.app.ports.weather import Place, WeatherNow, WeatherUnavailableError
from backend.app.services.briefing_phrases import (
    TodayTask,
    greeting,
    spoken_time,
    tasks_sentence,
    weather_sentence,
)
from backend.app.services.briefing_service import BriefingService, SavedPlace
from backend.app.tools.base import ToolContext, ToolError
from backend.app.tools.briefing_tools import GetBriefingTool, SetBriefingPlaceTool
from shared.config.settings import BriefingSettings
from shared.domain.tools import RequestChannel

# 2026-12-17 08:30(서울) = 전날 23:30 UTC.
_MORNING = datetime(2026, 12, 16, 23, 30, tzinfo=UTC)
_SEOUL = Place("서울특별시", 37.57, 126.98)
_WEATHER = WeatherNow(temperature=3.3, code=1, high=5.7, low=-0.6, rain_chance=60)
_CONTEXT = ToolContext(
    turn_id="t1",
    conversation_id=None,
    channel=RequestChannel.VOICE,
    now=_MORNING,
)


def _at(hour: int, minute: int = 0) -> datetime:
    return datetime(2026, 12, 17, hour, minute)


# ── 말할 글 ─────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("hour", "expected"),
    [
        (5, "좋은 아침입니다."),
        (11, "좋은 아침입니다."),
        (12, "좋은 오후입니다."),
        (17, "좋은 오후입니다."),
        (18, "좋은 저녁입니다."),
        (2, "좋은 저녁입니다."),
    ],
)
def test_the_greeting_follows_the_time_of_day(hour: int, expected: str) -> None:
    assert greeting(hour) == expected


def test_the_weather_is_said_with_the_right_particle_and_below_zero() -> None:
    assert weather_sentence("서울", _WEATHER) == (
        "지금 서울은 3도, 대체로 맑음입니다. 오늘 최고 6도, 최저 영하 1도입니다. "
        "비나 눈이 올 확률은 60%입니다."
    )
    quiet = WeatherNow(temperature=-4.6, code=71, high=None, low=None, rain_chance=10)
    assert weather_sentence("수원시", quiet) == "지금 수원시는 영하 5도, 약한 눈입니다."


@pytest.mark.parametrize(
    ("at", "expected"),
    [
        (_at(0), "밤 12시"),
        (_at(9, 30), "오전 9시 30분"),
        (_at(12), "낮 12시"),
        (_at(14, 5), "오후 2시 5분"),
    ],
)
def test_times_are_said_the_korean_way(at: datetime, expected: str) -> None:
    assert spoken_time(at) == expected


def test_tasks_are_listed_up_to_three_and_the_rest_counted() -> None:
    tasks = [
        TodayTask("회의", _at(14)),
        TodayTask("운동", _at(18)),
        TodayTask("약 먹기", _at(21)),
        TodayTask("물 주기", _at(22)),
    ]

    assert tasks_sentence([]) is None
    assert tasks_sentence(tasks[:1]) == "오늘 할 일은 1건입니다. 오후 2시 회의."
    assert tasks_sentence(tasks) == (
        "오늘 할 일은 4건입니다. 오후 2시 회의, 오후 6시 운동, 오후 9시 약 먹기, 그리고 1건이 더 있습니다."
    )


# ── 서비스 ────────────────────────────────────────────────


class _Weather:
    """찾을 지역과 돌려줄 날씨를 정해 둔 가짜 날씨 서비스."""

    def __init__(self, *, places: dict[str, Place] | None = None, fails: bool = False) -> None:
        self.places = places if places is not None else {"서울": _SEOUL}
        self.fails = fails
        self.found: list[str] = []
        self.asked: list[Place] = []

    async def find_place(self, name: str) -> Place | None:
        self.found.append(name)
        if self.fails:
            raise WeatherUnavailableError("끊김")
        return self.places.get(name)

    async def now(self, place: Place, *, timezone: str) -> WeatherNow:
        self.asked.append(place)
        if self.fails:
            raise WeatherUnavailableError("끊김")
        return _WEATHER

    async def aclose(self) -> None:
        return None


class _Store:
    """메모리에 적어 두는 가짜 저장소."""

    def __init__(self) -> None:
        self.place: SavedPlace | None = None
        self.spoken_at: datetime | None = None

    async def saved_place(self) -> SavedPlace | None:
        return self.place

    async def save_place(self, place: SavedPlace) -> None:
        self.place = place

    async def last_spoken_at(self) -> datetime | None:
        return self.spoken_at

    async def mark_spoken(self, at: datetime) -> None:
        self.spoken_at = at


class _Kit:
    """브리핑 서비스와 가짜들."""

    def __init__(
        self,
        *,
        weather: _Weather | None = None,
        tasks: Sequence[TodayTask] = (),
        ready_after: int = 0,
        settings: BriefingSettings | None = None,
        tasks_fail: bool = False,
    ) -> None:
        self.weather = weather if weather is not None else _Weather()
        self.store = _Store()
        self.spoken: list[str] = []
        self.tasks = list(tasks)
        self.tasks_fail = tasks_fail
        self.asked_range: tuple[datetime, datetime] | None = None
        self.ready_calls = 0
        self.ready_after = ready_after
        self.sleeps: list[float] = []
        self.now = _MORNING
        self.service = BriefingService(
            settings=settings or BriefingSettings(_env_file=None),
            timezone="Asia/Seoul",
            weather=self.weather,
            store=self.store,
            today=self._today,
            announce=self.spoken.append,
            is_ready=self._is_ready,
            now=lambda: self.now,
            sleep=self._sleep,
        )

    async def _today(self, start: datetime, end: datetime) -> Sequence[TodayTask]:
        self.asked_range = (start, end)
        if self.tasks_fail:
            raise RuntimeError("DB가 내려감")
        return self.tasks

    async def _is_ready(self) -> bool:
        self.ready_calls += 1
        return self.ready_calls > self.ready_after

    async def _sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)


async def test_a_briefing_has_the_greeting_weather_and_todays_tasks() -> None:
    kit = _Kit(tasks=[TodayTask("회의", _at(14))])

    text = await kit.service.compose()

    assert text == (
        "좋은 아침입니다. 지금 서울은 3도, 대체로 맑음입니다. 오늘 최고 6도, 최저 영하 1도입니다. "
        "비나 눈이 올 확률은 60%입니다. 오늘 할 일은 1건입니다. 오후 2시 회의."
    )
    # 오늘 할 일은 지금부터 서울의 자정 전까지에서 찾습니다.
    assert kit.asked_range is not None
    start, end = kit.asked_range
    assert (start.hour, start.minute) == (8, 30)
    assert (end.day, end.hour) == (18, 0)


async def test_without_tasks_the_task_part_is_left_out() -> None:
    kit = _Kit()

    text = await kit.service.compose()

    assert "할 일" not in text


async def test_one_part_failing_does_not_stop_the_others() -> None:
    kit = _Kit(weather=_Weather(fails=True), tasks_fail=True)

    assert await kit.service.compose() == "좋은 아침입니다."


async def test_a_place_that_cannot_be_found_is_said_once_plainly() -> None:
    kit = _Kit(weather=_Weather(places={}))

    text = await kit.service.compose()

    assert "날씨는 지역 '서울'을 찾지 못해" in text


async def test_the_place_found_by_name_is_looked_up_only_once() -> None:
    kit = _Kit()

    await kit.service.compose()
    await kit.service.compose()

    assert kit.weather.found == ["서울"]


async def test_coordinates_in_the_settings_skip_the_lookup() -> None:
    settings = BriefingSettings(_env_file=None, place="우리 집", latitude=37.3, longitude=127.0)
    kit = _Kit(settings=settings)

    text = await kit.service.compose()

    assert kit.weather.found == []
    assert kit.weather.asked[0].latitude == 37.3
    assert "지금 우리 집은" in text


async def test_an_empty_place_leaves_the_weather_out() -> None:
    kit = _Kit(settings=BriefingSettings(_env_file=None, place=""))

    assert await kit.service.compose() == "좋은 아침입니다."


async def test_another_place_can_be_asked_for_just_this_once() -> None:
    weather = _Weather(places={"서울": _SEOUL, "부산": Place("부산광역시", 35.1, 129.0)})
    kit = _Kit(weather=weather)

    text = await kit.service.compose(place="부산")

    assert "지금 부산은" in text
    assert kit.store.place is None


async def test_setting_the_place_saves_it_and_it_is_used_from_then_on() -> None:
    weather = _Weather(places={"서울": _SEOUL, "수원": Place("수원시", 37.28, 127.0)})
    kit = _Kit(weather=weather)

    saved, found = await kit.service.set_place(" 수원 ")
    text = await kit.service.compose()

    assert (saved.label, found) == ("수원", "수원시")
    assert "지금 수원은" in text
    assert await kit.service.place_label() == "수원"


async def test_on_start_it_waits_until_it_can_speak_then_briefs_once() -> None:
    kit = _Kit(ready_after=2)

    await kit.service.greet_on_start()

    assert kit.sleeps == [2.0, 2.0]
    assert len(kit.spoken) == 1
    assert kit.spoken[0].startswith("좋은 아침입니다.")
    assert kit.store.spoken_at == _MORNING


async def test_on_start_it_skips_when_it_briefed_a_moment_ago() -> None:
    kit = _Kit()
    kit.store.spoken_at = _MORNING - timedelta(minutes=10)

    await kit.service.greet_on_start()

    assert kit.spoken == []


async def test_on_start_it_gives_up_when_it_never_gets_ready() -> None:
    kit = _Kit(ready_after=10_000, settings=BriefingSettings(_env_file=None, wait_seconds=6))

    await kit.service.greet_on_start()

    assert kit.spoken == []
    assert sum(kit.sleeps) == 6


async def test_turned_off_it_does_not_start() -> None:
    kit = _Kit(settings=BriefingSettings(_env_file=None, enabled=False))

    kit.service.start()
    await kit.service.aclose()

    assert kit.ready_calls == 0


# ── 도구 ────────────────────────────────────────────────────


async def test_the_briefing_tool_returns_the_briefing() -> None:
    kit = _Kit()
    tool = GetBriefingTool(briefing=kit.service)

    output = await tool.run({}, _CONTEXT)

    assert output.text.startswith("좋은 아침입니다. 지금 서울은")
    assert tool.spec.unattended_allowed


async def test_the_place_tool_saves_and_reports_the_found_name() -> None:
    kit = _Kit(weather=_Weather(places={"수원": Place("수원시", 37.28, 127.0)}))
    tool = SetBriefingPlaceTool(briefing=kit.service)

    output = await tool.run({"place": "수원"}, _CONTEXT)

    assert output.text == "브리핑과 날씨의 지역을 '수원'(수원시)(으)로 정했습니다."
    assert kit.store.place is not None


async def test_the_place_tool_says_plainly_when_the_place_is_unknown() -> None:
    kit = _Kit(weather=_Weather(places={}))
    tool = SetBriefingPlaceTool(briefing=kit.service)

    with pytest.raises(ToolError, match="찾지 못했습니다"):
        await tool.run({"place": "없는곳"}, _CONTEXT)
    assert kit.store.place is None


# ── 날씨 어댑터 ─────────────────────────────────────────────


def _open_meteo(transport: httpx.MockTransport) -> OpenMeteoWeather:
    """설정의 기본 주소로 날씨 어댑터를 만듭니다. 요청은 가짜 전송 계층이 받습니다."""
    settings = BriefingSettings(_env_file=None)
    return OpenMeteoWeather(
        geocoding_url=settings.weather_geocoding_url,
        forecast_url=settings.weather_forecast_url,
        timeout_seconds=1,
        transport=transport,
    )


def _transport(answers: dict[str, Any], seen: list[httpx.Request]) -> httpx.MockTransport:
    def handle(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if request.url.host.startswith("geocoding"):
            name = request.url.params["name"]
            return httpx.Response(
                200, json={"results": answers.get(name, [])} if name in answers else {}
            )
        return httpx.Response(200, json=answers["forecast"])

    return httpx.MockTransport(handle)


async def test_a_short_korean_name_is_tried_with_region_endings() -> None:
    seen: list[httpx.Request] = []
    answers = {
        "부산": [{"name": "부산", "latitude": 37.0, "longitude": 128.0, "feature_code": "MT"}],
        "부산광역시": [
            {"name": "부산광역시", "latitude": 35.1, "longitude": 129.03, "population": 3_400_000}
        ],
    }
    weather = _open_meteo(_transport(answers, seen))

    place = await weather.find_place("부산")
    await weather.aclose()

    assert place == Place("부산광역시", 35.1, 129.03)
    assert [request.url.params["name"] for request in seen] == ["부산", "부산특별시", "부산광역시"]


async def test_an_english_name_is_searched_as_it_is() -> None:
    seen: list[httpx.Request] = []
    answers = {
        "Seoul": [{"name": "서울특별시", "latitude": 37.57, "longitude": 126.98, "population": 10}]
    }
    weather = _open_meteo(_transport(answers, seen))

    place = await weather.find_place("Seoul")
    await weather.aclose()

    assert place is not None and place.name == "서울특별시"
    assert len(seen) == 1


async def test_the_forecast_is_read_into_the_weather() -> None:
    seen: list[httpx.Request] = []
    forecast = {
        "current": {"temperature_2m": 3.3, "weather_code": 1},
        "daily": {
            "temperature_2m_max": [5.7],
            "temperature_2m_min": [2.8],
            "precipitation_probability_max": [100],
        },
    }
    weather = _open_meteo(_transport({"forecast": forecast}, seen))

    now = await weather.now(_SEOUL, timezone="Asia/Seoul")
    await weather.aclose()

    assert now == WeatherNow(temperature=3.3, code=1, high=5.7, low=2.8, rain_chance=100)
    # 보내는 것은 좌표와 시간대뿐입니다.
    params = dict(seen[0].url.params)
    assert set(params) == {"latitude", "longitude", "current", "daily", "timezone", "forecast_days"}


async def test_an_unreachable_service_is_reported_as_unavailable() -> None:
    def refuse(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("끊김", request=request)

    weather = _open_meteo(httpx.MockTransport(refuse))

    with pytest.raises(WeatherUnavailableError):
        await weather.find_place("서울")
    with pytest.raises(WeatherUnavailableError):
        await weather.now(_SEOUL, timezone="Asia/Seoul")
    await weather.aclose()


@pytest.mark.parametrize(
    ("request_text", "refused"),
    [
        ("부산 날씨 어때?", True),
        ("내일 제주 비 와?", True),
        ("날씨 지역을 수원으로 바꿔줘", False),
        ("나 부산 살아", False),
        ("브리핑 지역 설정을 대전으로 해 줘", False),
        ("브리핑 지역을 서울로 해 줘", False),
        ("날씨는 부산으로 맞춰 줘", False),
        ("부산 지역 날씨 알려 줘", True),
    ],
)
def test_the_place_tool_is_only_for_setting_the_place(request_text: str, refused: bool) -> None:
    tool = SetBriefingPlaceTool(briefing=_Kit().service)

    reason = tool.mismatch({"place": "부산"}, request_text)

    assert (reason is not None) is refused
    if reason is not None:
        assert "get_briefing의 place에 '부산'" in reason
