"""Open-Meteo (free, no key): today's forecast, sunrise/sunset, daylight delta vs yesterday."""
from __future__ import annotations

from typing import Any

from ..config import LAT, LON, TZ
from ..util import get_json

WMO = {
    0: "clear", 1: "mostly clear", 2: "partly cloudy", 3: "overcast", 45: "fog", 48: "rime fog",
    51: "light drizzle", 53: "drizzle", 55: "heavy drizzle", 56: "freezing drizzle", 57: "freezing drizzle",
    61: "light rain", 63: "rain", 65: "heavy rain", 66: "freezing rain", 67: "freezing rain",
    71: "light snow", 73: "snow", 75: "heavy snow", 77: "snow grains", 80: "rain showers", 81: "rain showers",
    82: "violent showers", 85: "snow showers", 86: "heavy snow showers", 95: "thunderstorm", 96: "thunderstorm w/ hail",
    99: "thunderstorm w/ hail",
}


def _hm(seconds: float | None) -> str:
    if seconds is None:
        return "?"
    s = int(seconds)
    return f"{s // 3600}h {s % 3600 // 60:02d}m"


def collect() -> dict[str, Any]:
    data = get_json(
        "https://api.open-meteo.com/v1/forecast",
        params={
            "latitude": LAT,
            "longitude": LON,
            "timezone": str(TZ),
            "past_days": 1,
            "forecast_days": 2,
            "wind_speed_unit": "ms",
            "current": "temperature_2m,apparent_temperature,wind_speed_10m,wind_gusts_10m,weather_code,precipitation",
            "daily": "temperature_2m_max,temperature_2m_min,precipitation_sum,precipitation_probability_max,"
            "wind_speed_10m_max,wind_gusts_10m_max,weather_code,sunrise,sunset,daylight_duration",
            "hourly": "temperature_2m,precipitation,wind_speed_10m,weather_code",
        },
    )
    d = data["daily"]
    # index 0 = yesterday (past_days=1), 1 = today, 2 = tomorrow
    def day(i: int) -> dict[str, Any]:
        return {
            "date": d["time"][i],
            "t_max": d["temperature_2m_max"][i],
            "t_min": d["temperature_2m_min"][i],
            "precip_mm": d["precipitation_sum"][i],
            "precip_prob": d["precipitation_probability_max"][i],
            "wind_max_ms": d["wind_speed_10m_max"][i],
            "gust_max_ms": d["wind_gusts_10m_max"][i],
            "summary": WMO.get(d["weather_code"][i], f"code {d['weather_code'][i]}"),
            "sunrise": d["sunrise"][i][-5:],
            "sunset": d["sunset"][i][-5:],
            "daylight": _hm(d["daylight_duration"][i]),
            "daylight_s": d["daylight_duration"][i],
        }

    today, tomorrow, yday = day(1), day(2), day(0)
    delta = (today["daylight_s"] or 0) - (yday["daylight_s"] or 0)
    today["daylight_delta_min"] = round(delta / 60, 1)

    h = data["hourly"]
    hours = []
    for t, temp, pr, w, code in zip(h["time"], h["temperature_2m"], h["precipitation"], h["wind_speed_10m"], h["weather_code"]):
        if t.startswith(today["date"]) and 7 <= int(t[11:13]) <= 22 and int(t[11:13]) % 3 == 1:
            hours.append({"h": t[11:16], "t": temp, "mm": pr, "wind": w, "w": WMO.get(code, "?")})

    c = data.get("current", {})
    return {
        "now": {
            "t": c.get("temperature_2m"),
            "feels": c.get("apparent_temperature"),
            "wind_ms": c.get("wind_speed_10m"),
            "gust_ms": c.get("wind_gusts_10m"),
            "summary": WMO.get(c.get("weather_code"), "?"),
        },
        "today": today,
        "tomorrow": tomorrow,
        "hours": hours,
        "source": "Open-Meteo",
    }
