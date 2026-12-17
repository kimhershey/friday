"""
@file weather.py
@description port — 지역을 찾고 그 지역의 지금 날씨를 묻는 쪽의 인터페이스입니다(PRO-03).
@module backend.app.ports.weather
"""

from dataclasses import dataclass
from typing import Protocol


class WeatherUnavailableError(Exception):
    """날씨 서비스에 닿지 못했거나 답을 읽지 못했습니다(인터넷이 끊긴 때 등)."""


@dataclass(frozen=True)
class Place:
    """
    날씨를 물을 지역.

    @param name: 찾은 지역의 이름(예: 서울특별시)
    @param latitude: 위도
    @param longitude: 경도
    """

    name: str
    latitude: float
    longitude: float


@dataclass(frozen=True)
class WeatherNow:
    """
    한 지역의 지금 날씨와 오늘의 예보.

    @param temperature: 지금 기온(섭씨)
    @param code: 지금 날씨의 WMO 날씨 코드
    @param high: 오늘 최고 기온(섭씨). 모르면 None
    @param low: 오늘 최저 기온(섭씨). 모르면 None
    @param rain_chance: 오늘 비나 눈이 올 확률(%)의 최댓값. 모르면 None
    """

    temperature: float
    code: int
    high: float | None = None
    low: float | None = None
    rain_chance: int | None = None


class WeatherSource(Protocol):
    """지역을 찾고 날씨를 묻는 쪽의 인터페이스. 서비스에 닿지 못하면 WeatherUnavailableError를 냅니다."""

    async def find_place(self, name: str) -> Place | None:
        """
        지역의 이름으로 좌표를 찾습니다.

        @param name: 사용자가 말한 지역 이름(예: 서울, 수원, Busan)
        @returns: 찾은 지역. 그런 이름의 지역이 없으면 None
        @raises WeatherUnavailableError: 서비스에 닿지 못했을 때
        """
        ...

    async def now(self, place: Place, *, timezone: str) -> WeatherNow:
        """
        지역의 지금 날씨와 오늘의 예보를 묻습니다.

        @param place: 지역
        @param timezone: 오늘을 셀 시간대 이름(IANA)
        @returns: 날씨
        @raises WeatherUnavailableError: 서비스에 닿지 못했거나 답을 읽지 못했을 때
        """
        ...

    async def aclose(self) -> None:
        """열어 둔 연결을 닫습니다."""
        ...
