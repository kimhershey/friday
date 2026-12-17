"""
@file briefing_service.py
@description service 계층 — 프라이데이를 켤 때와 사용자가 시킬 때 브리핑합니다(PRO-03의 첫 단계).
@module backend.app.services.briefing_service

브리핑은 세 꼭지를 차례대로 모읍니다.

1. 시간대에 맞는 인사(좋은 아침입니다 / 좋은 오후입니다 / 좋은 저녁입니다)
2. 정한 지역의 지금 기온과 날씨, 오늘의 최고·최저 기온(날씨 서비스에 닿을 때)
3. 오늘 남은 할 일(알람, 알림, 명령 예약). 없으면 말하지 않습니다.

꼭지 하나가 실패해도 나머지는 말합니다. 모델을 쓰지 않으므로 추론 엔진이 뜨기 전에도 말합니다.

켤 때의 브리핑은 호스트 에이전트가 붙고 음성 합성이 준비된 뒤에 한 번 합니다. 말은 예약 알림의 안내 길로
맡겨, 듣거나 답하는 중이면 기다렸다 말하고 조용한 시간에는 말하지 않습니다. 백엔드만 다시 뜬 경우처럼
정한 간격 안에 이미 브리핑했으면 다시 하지 않습니다.

지역은 환경변수(FRIDAY_BRIEFING_PLACE)의 이름이나 좌표를 쓰고, 사용자가 말로 바꾸면 settings 테이블에
적어 두고 그것을 씁니다.
"""

import asyncio
import logging
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, Protocol
from zoneinfo import ZoneInfo

from backend.app.ports.weather import Place, WeatherSource, WeatherUnavailableError
from backend.app.services.briefing_phrases import (
    TodayTask,
    greeting,
    place_not_found,
    tasks_sentence,
    weather_sentence,
)
from shared.config.settings import BriefingSettings
from shared.db.engine import SessionFactory, session_scope
from shared.db.repositories.schedules_repository import SchedulesRepository
from shared.db.repositories.settings_repository import SettingsRepository
from shared.domain.schedules import ScheduleKind

logger = logging.getLogger(__name__)

# settings 테이블의 키: 말로 정한 지역, 마지막으로 켤 때 브리핑한 시각.
PLACE_KEY = "briefing.place"
LAST_SPOKEN_KEY = "briefing.last_spoken_at"
# 오늘 할 일로 말하는 예약의 종류. 미뤄 둔 전원 동작은 할 일이 아니므로 뺍니다.
_TASK_KINDS = (ScheduleKind.ALARM, ScheduleKind.REMINDER, ScheduleKind.COMMAND)


class PlaceNotFoundError(Exception):
    """그런 이름의 지역을 찾지 못했습니다."""


@dataclass(frozen=True)
class SavedPlace:
    """
    브리핑에서 날씨를 말할 지역.

    @param label: 말할 때 쓰는 이름(사용자가 말한 그대로, 예: 서울)
    @param latitude: 위도
    @param longitude: 경도
    """

    label: str
    latitude: float
    longitude: float


class BriefingStore(Protocol):
    """브리핑의 지역과 마지막으로 브리핑한 시각을 적어 두는 곳."""

    async def saved_place(self) -> SavedPlace | None:
        """말로 정한 지역. 없으면 None."""
        ...

    async def save_place(self, place: SavedPlace) -> None:
        """말로 정한 지역을 적어 둡니다."""
        ...

    async def last_spoken_at(self) -> datetime | None:
        """마지막으로 켤 때 브리핑한 시각(UTC). 없으면 None."""
        ...

    async def mark_spoken(self, at: datetime) -> None:
        """켤 때 브리핑한 시각을 적어 둡니다."""
        ...


# 오늘 남은 할 일을 읽는 함수. (지금, 오늘이 끝나는 시각)을 받아 시각 순으로 내줍니다.
type TodayReader = Callable[[datetime, datetime], Awaitable[Sequence[TodayTask]]]


def _number(value: object) -> float | None:
    """숫자면 실수로, 아니면 None."""
    return float(value) if isinstance(value, int | float) else None


class SettingsBriefingStore:
    """
    settings 테이블에 브리핑의 지역과 시각을 적어 두는 곳.

    @param session_factory: DB 세션을 만드는 공장
    """

    def __init__(self, *, session_factory: SessionFactory) -> None:
        self._session_factory = session_factory

    async def saved_place(self) -> SavedPlace | None:
        """적어 둔 지역을 읽습니다. 모양이 틀렸으면 없는 것으로 봅니다."""
        async with session_scope(self._session_factory) as session:
            stored: Any = await SettingsRepository(session).get(PLACE_KEY)
        if not isinstance(stored, dict):
            return None
        label = stored.get("label")
        latitude = _number(stored.get("latitude"))
        longitude = _number(stored.get("longitude"))
        if not isinstance(label, str) or not label or latitude is None or longitude is None:
            return None
        return SavedPlace(label=label, latitude=latitude, longitude=longitude)

    async def save_place(self, place: SavedPlace) -> None:
        """지역을 적어 둡니다."""
        value = {"label": place.label, "latitude": place.latitude, "longitude": place.longitude}
        async with session_scope(self._session_factory) as session:
            await SettingsRepository(session).set(PLACE_KEY, value)

    async def last_spoken_at(self) -> datetime | None:
        """마지막으로 켤 때 브리핑한 시각을 읽습니다."""
        async with session_scope(self._session_factory) as session:
            stored = await SettingsRepository(session).get(LAST_SPOKEN_KEY)
        if not isinstance(stored, str):
            return None
        try:
            return datetime.fromisoformat(stored)
        except ValueError:
            return None

    async def mark_spoken(self, at: datetime) -> None:
        """켤 때 브리핑한 시각을 적어 둡니다."""
        async with session_scope(self._session_factory) as session:
            await SettingsRepository(session).set(LAST_SPOKEN_KEY, at.isoformat())


class ScheduleTodayReader:
    """
    예약에서 오늘 남은 할 일을 읽습니다.

    @param session_factory: DB 세션을 만드는 공장
    @param timezone: 사용자의 시간대 이름. 할 일의 시각을 이 시간대로 옮깁니다.
    """

    def __init__(self, *, session_factory: SessionFactory, timezone: str) -> None:
        self._session_factory = session_factory
        self._zone = ZoneInfo(timezone)

    async def __call__(self, start: datetime, end: datetime) -> Sequence[TodayTask]:
        """켜진 예약 가운데 다음에 울리거나 수행할 시각이 [start, end) 안에 있는 것을 시각 순으로 내줍니다."""
        async with session_scope(self._session_factory) as session:
            rows = await SchedulesRepository(session).list_rows(kinds=_TASK_KINDS)
        return [
            TodayTask(title=row.title, at=row.next_run_at.astimezone(self._zone))
            for row in rows
            if row.is_enabled and row.next_run_at is not None and start <= row.next_run_at < end
        ]


class BriefingService:
    """
    브리핑을 만들고, 켤 때 한 번 말하게 맡기는 서비스.

    @param settings: 브리핑의 설정(지역, 다시 하지 않는 간격, 기다리는 시간)
    @param timezone: 사용자의 시간대 이름
    @param weather: 지역을 찾고 날씨를 묻는 곳
    @param store: 말로 정한 지역과 마지막으로 브리핑한 시각을 적어 두는 곳
    @param today: 오늘 남은 할 일을 읽는 함수
    @param announce: 켤 때의 브리핑을 맡기는 함수. 말할 틈에 말해 줍니다(예약 알림의 안내 길).
    @param is_ready: 지금 말할 수 있는지(호스트 에이전트가 붙고 음성 합성이 준비됐는지) 묻는 함수
    @param now: 지금 시각(UTC)을 주는 함수. 테스트에서 바꿉니다.
    @param sleep: 기다리는 함수. 테스트에서 바꿉니다.
    @param poll_seconds: 준비됐는지 다시 묻는 간격
    """

    def __init__(
        self,
        *,
        settings: BriefingSettings,
        timezone: str,
        weather: WeatherSource,
        store: BriefingStore,
        today: TodayReader,
        announce: Callable[[str], None],
        is_ready: Callable[[], Awaitable[bool]],
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        poll_seconds: float = 2.0,
    ) -> None:
        self._settings = settings
        self._timezone = timezone
        self._zone = ZoneInfo(timezone)
        self._weather = weather
        self._store = store
        self._today = today
        self._announce = announce
        self._is_ready = is_ready
        self._now = now
        self._sleep = sleep
        self._poll_seconds = poll_seconds
        # 환경변수의 지역 이름으로 찾은 좌표. 찾은 뒤에는 다시 묻지 않습니다.
        self._found_default: Place | None = None
        self._task: asyncio.Task[None] | None = None

    # ── 브리핑 만들기 ───────────────────────────────────────────

    async def compose(self, *, place: str | None = None) -> str:
        """
        지금의 브리핑 글을 만듭니다. 꼭지 하나가 실패해도 나머지로 만듭니다.

        @param place: 이번에만 날씨를 볼 다른 지역의 이름. 비우면 정한 지역
        @returns: 말할 글
        """
        local_now = self._now().astimezone(self._zone)
        parts = [greeting(local_now.hour)]
        weather = await self._weather_part(place)
        if weather:
            parts.append(weather)
        tasks = await self._tasks_part(local_now)
        if tasks:
            parts.append(tasks)
        return " ".join(parts)

    async def _weather_part(self, place: str | None) -> str | None:
        """날씨의 꼭지. 지역을 정하지 않았거나 날씨 서비스에 닿지 못했으면 None."""
        try:
            if place is not None and place.strip():
                label = place.strip()
                found = await self._weather.find_place(label)
            else:
                label, found = await self._home_place()
            if not label:
                return None
            if found is None:
                return place_not_found(label)
            weather = await self._weather.now(found, timezone=self._timezone)
        except WeatherUnavailableError:
            # 인터넷이 끊겼을 때 등. 날씨만 빼고 나머지를 말합니다.
            return None
        except Exception:
            logger.exception("브리핑의 날씨 꼭지를 만들지 못했습니다")
            return None
        return weather_sentence(label, weather)

    async def _home_place(self) -> tuple[str, Place | None]:
        """
        브리핑의 지역을 고릅니다. 말로 정한 지역, 환경변수의 좌표, 환경변수의 이름 차례입니다.

        @returns: (말할 때 쓰는 이름, 좌표). 이름이 비면 지역을 정하지 않은 것, 좌표가 None이면 찾지 못한 것
        @raises WeatherUnavailableError: 이름으로 찾다가 서비스에 닿지 못했을 때
        """
        saved = await self._store.saved_place()
        if saved is not None:
            return saved.label, Place(saved.label, saved.latitude, saved.longitude)
        label = self._settings.place.strip()
        latitude, longitude = self._settings.latitude, self._settings.longitude
        if latitude is not None and longitude is not None:
            return label or "이곳", Place(label, latitude, longitude)
        if not label:
            return "", None
        if self._found_default is None:
            self._found_default = await self._weather.find_place(label)
        return label, self._found_default

    async def _tasks_part(self, local_now: datetime) -> str | None:
        """오늘 할 일의 꼭지. 남은 할 일이 없거나 읽지 못했으면 None."""
        end_of_day = (local_now + timedelta(days=1)).replace(
            hour=0, minute=0, second=0, microsecond=0
        )
        try:
            tasks = await self._today(local_now, end_of_day)
        except Exception:
            logger.exception("브리핑의 오늘 할 일 꼭지를 만들지 못했습니다")
            return None
        return tasks_sentence(tasks)

    # ── 지역 정하기 ────────────────────────────────────────────

    async def set_place(self, name: str) -> tuple[SavedPlace, str]:
        """
        브리핑의 지역을 바꿉니다.

        @param name: 지역 이름(예: 수원)
        @returns: (적어 둔 지역, 날씨 서비스가 찾은 이름)
        @raises PlaceNotFoundError: 그런 지역을 찾지 못했을 때
        @raises WeatherUnavailableError: 날씨 서비스에 닿지 못했을 때
        """
        label = name.strip()
        found = await self._weather.find_place(label) if label else None
        if found is None:
            raise PlaceNotFoundError(label)
        saved = SavedPlace(label=label, latitude=found.latitude, longitude=found.longitude)
        await self._store.save_place(saved)
        return saved, found.name

    async def place_label(self) -> str:
        """지금 브리핑의 지역 이름. 정하지 않았으면 빈 글."""
        saved = await self._store.saved_place()
        if saved is not None:
            return saved.label
        return self._settings.place.strip()

    # ── 켤 때 한 번 ─────────────────────────────────────────────

    def start(self) -> None:
        """켤 때의 브리핑을 준비합니다. 설정에서 껐으면 아무것도 하지 않습니다. 백엔드가 뜰 때 부릅니다."""
        if self._settings.enabled and self._task is None:
            self._task = asyncio.create_task(self.greet_on_start())

    async def aclose(self) -> None:
        """기다리던 켤 때의 브리핑을 그만둡니다."""
        if self._task is not None:
            self._task.cancel()
            await asyncio.gather(self._task, return_exceptions=True)

    async def greet_on_start(self) -> None:
        """말할 수 있게 되기를 기다렸다가 브리핑을 한 번 맡깁니다. 실패해도 백엔드를 멈추지 않습니다."""
        try:
            if not await self._wait_until_ready():
                logger.info(
                    "%.0f초 안에 말할 준비가 되지 않아 켤 때의 브리핑을 하지 않습니다",
                    self._settings.wait_seconds,
                )
                return
            now = self._now()
            last = await self._store.last_spoken_at()
            gap = timedelta(minutes=self._settings.min_gap_minutes)
            if last is not None and now - last < gap:
                logger.info("최근에 브리핑해서 켤 때의 브리핑을 건너뜁니다")
                return
            text = await self.compose()
            await self._store.mark_spoken(now)
            self._announce(text)
            logger.info("켤 때의 브리핑을 맡겼습니다(%d자)", len(text))
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("켤 때의 브리핑을 하지 못했습니다")

    async def _wait_until_ready(self) -> bool:
        """말할 수 있게 될 때까지 기다립니다. 정한 시간 안에 되지 않으면 False."""
        waited = 0.0
        while True:
            try:
                if await self._is_ready():
                    return True
            except Exception:
                logger.debug("말할 준비를 묻지 못했습니다", exc_info=True)
            if waited >= self._settings.wait_seconds:
                return False
            await self._sleep(self._poll_seconds)
            waited += self._poll_seconds
