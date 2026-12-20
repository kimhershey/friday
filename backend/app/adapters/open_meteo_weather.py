"""
@file open_meteo_weather.py
@description adapter — Open-Meteo(키가 필요 없는 공개 날씨 API)로 지역을 찾고 지금 날씨를 묻습니다(PRO-03).
@module backend.app.adapters.open_meteo_weather

보내는 것은 지역의 이름(찾을 때)과 좌표, 시간대뿐입니다. 사용자의 다른 정보는 보내지 않습니다.

지역 찾기는 두 글자 이름("서울", "부산")을 정확히 같은 이름으로만 찾고, 그런 이름은 산이나 작은 마을로
나오기 쉽습니다. 그래서 이름 그대로 찾은 결과에 인구가 없으면 "특별시", "광역시", "시", "군"을 붙여 다시
찾고, 인구가 가장 많은 곳을 고릅니다("서울" → 서울특별시, "수원" → 수원시).
"""

import logging
from typing import Any

import httpx

from backend.app.ports.weather import Place, WeatherNow, WeatherUnavailableError

logger = logging.getLogger(__name__)

# 이름 그대로 찾지 못했을 때 붙여 보는 행정 구역의 끝말(차례대로).
_REGION_SUFFIXES = ("특별시", "광역시", "특별자치시", "특별자치도", "시", "군")
# 이미 행정 구역의 끝말로 끝나는 이름은 그대로만 찾습니다.
_ENDS_AS_REGION = ("시", "군", "구", "도", "읍", "면", "동")


def _candidates(name: str) -> list[str]:
    """찾아볼 이름을 차례대로 내줍니다."""
    if name.endswith(_ENDS_AS_REGION) or not any("가" <= letter <= "힣" for letter in name):
        return [name]
    return [name, *(name + suffix for suffix in _REGION_SUFFIXES)]


def _population(result: dict[str, Any]) -> int:
    """찾은 곳의 인구. 모르면 0."""
    value = result.get("population")
    return value if isinstance(value, int) else 0


def _to_place(result: dict[str, Any]) -> Place | None:
    """찾은 결과 하나를 지역으로 옮깁니다. 좌표가 없으면 None."""
    latitude = result.get("latitude")
    longitude = result.get("longitude")
    if not isinstance(latitude, int | float) or not isinstance(longitude, int | float):
        return None
    return Place(name=str(result.get("name") or ""), latitude=latitude, longitude=longitude)


def _first(values: object) -> Any:
    """오늘 하루치 예보 목록에서 첫 값을 꺼냅니다. 없으면 None."""
    if isinstance(values, list) and values:
        return values[0]
    return None


def _number(value: object) -> float | None:
    """숫자면 실수로, 아니면 None."""
    return float(value) if isinstance(value, int | float) else None


class OpenMeteoWeather:
    """
    Open-Meteo로 날씨를 묻는 어댑터.

    @param geocoding_url: 지역의 이름으로 좌표를 찾는 주소(설정 FRIDAY_BRIEFING_WEATHER_GEOCODING_URL)
    @param forecast_url: 좌표로 날씨를 묻는 주소(설정 FRIDAY_BRIEFING_WEATHER_FORECAST_URL)
    @param timeout_seconds: 요청 하나의 시간 한도
    @param transport: HTTP 전송 계층. 테스트에서만 넣습니다.
    """

    def __init__(
        self,
        *,
        geocoding_url: str,
        forecast_url: str,
        timeout_seconds: float,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._geocoding_url = geocoding_url
        self._forecast_url = forecast_url
        self._client = httpx.AsyncClient(timeout=timeout_seconds, transport=transport)

    async def find_place(self, name: str) -> Place | None:
        """이름으로 지역을 찾습니다. 인구가 있는 곳을 찾으면 그만 찾습니다."""
        fallback: Place | None = None
        for candidate in _candidates(name.strip()):
            results = await self._search(candidate)
            populated = [result for result in results if _population(result) > 0]
            if populated:
                return _to_place(max(populated, key=_population))
            if fallback is None and results:
                fallback = _to_place(results[0])
        return fallback

    async def _search(self, name: str) -> list[dict[str, Any]]:
        """지역 이름 하나로 찾습니다. 없으면 빈 목록."""
        params: dict[str, str | float | int] = {
            "name": name,
            "count": 5,
            "language": "ko",
            "format": "json",
        }
        body = await self._get_json(self._geocoding_url, params)
        results = body.get("results") if isinstance(body, dict) else None
        return (
            [item for item in results if isinstance(item, dict)]
            if isinstance(results, list)
            else []
        )

    async def _get_json(self, url: str, params: dict[str, str | float | int]) -> object:
        """GET으로 묻고 JSON 본문을 읽습니다. 닿지 못했거나 읽지 못했으면 WeatherUnavailableError."""
        try:
            response = await self._client.get(url, params=params)
            response.raise_for_status()
            return response.json()
        except (httpx.HTTPError, ValueError) as error:
            # 주소와 인자(좌표)는 남기지 않고 오류의 종류만 남깁니다.
            logger.warning("날씨 서비스에 묻지 못했습니다: %s", type(error).__name__)
            raise WeatherUnavailableError(type(error).__name__) from error

    async def now(self, place: Place, *, timezone: str) -> WeatherNow:
        """지역의 지금 기온과 날씨, 오늘의 최고·최저 기온과 비 올 확률을 묻습니다."""
        params: dict[str, str | float | int] = {
            "latitude": round(place.latitude, 4),
            "longitude": round(place.longitude, 4),
            "current": "temperature_2m,weather_code",
            "daily": "temperature_2m_max,temperature_2m_min,precipitation_probability_max",
            "timezone": timezone,
            "forecast_days": 1,
        }
        body = await self._get_json(self._forecast_url, params)
        current = body.get("current") if isinstance(body, dict) else None
        daily = body.get("daily") if isinstance(body, dict) else None
        if not isinstance(current, dict):
            raise WeatherUnavailableError("지금 날씨가 없음")
        temperature = _number(current.get("temperature_2m"))
        code = current.get("weather_code")
        if temperature is None or not isinstance(code, int):
            raise WeatherUnavailableError("기온이나 날씨 코드가 없음")
        daily = daily if isinstance(daily, dict) else {}
        rain = _number(_first(daily.get("precipitation_probability_max")))
        return WeatherNow(
            temperature=temperature,
            code=code,
            high=_number(_first(daily.get("temperature_2m_max"))),
            low=_number(_first(daily.get("temperature_2m_min"))),
            rain_chance=round(rain) if rain is not None else None,
        )

    async def aclose(self) -> None:
        """열어 둔 연결을 닫습니다."""
        await self._client.aclose()
