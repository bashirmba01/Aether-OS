# MBA JINN — (c) 2026 Bashir — MIT License. Free and open source.
"""Free no-key web tools for MBA JINN.

Everything here works with zero API keys and zero signup — only
``requests`` + stdlib. Network is needed; all calls are read-only GETs.

- :func:`weather` — Open-Meteo (https://open-meteo.com) — "mausam batao"
- :func:`convert_currency` — Frankfurter (https://www.frankfurter.app)
  — "100 dollar kitne rupees"
- :func:`prayer_times` — Aladhan (https://aladhan.com)
  — "namaz ke auqat"

Module imports must stay light: no network calls at import time.
"""

from __future__ import annotations

import requests

from core.config import get

_TIMEOUT = 15

# Open-Meteo weathercode -> short Roman Urdu description.
_WEATHER_CODES = {
    0: "saaf aasmaan",
    1: "halke baadal", 2: "baadal", 3: "ghanay baadal",
    45: "dhund", 48: "jamne wali dhund",
    51: "halki boonda-bandi", 53: "boonda-bandi", 55: "tez boonda-bandi",
    61: "halki barish", 63: "barish", 65: "tez barish",
    71: "halki barf", 73: "barf", 75: "tez barf",
    80: "halki baarish ke chheente", 81: "baarish ke chheente",
    82: "tez baarish ke chheente",
    95: "garaj-chamak", 96: "garaj-chamak (aula)", 99: "tez garaj-chamak (aula)",
}


def _get_json(url: str, params: dict | None = None) -> dict:
    try:
        resp = requests.get(url, params=params, timeout=_TIMEOUT)
    except Exception as exc:
        raise RuntimeError(f"Network request failed: {exc}") from exc
    if resp.status_code >= 400:
        raise RuntimeError(
            f"Request failed (HTTP {resp.status_code}): {resp.text[:200]}"
        )
    try:
        return resp.json()
    except ValueError as exc:
        raise RuntimeError("Server returned an unexpected response.") from exc


def _met_norway_weather(lat: float, lon: float, city_name: str) -> str:
    """Fallback to MET Norway Locationforecast 2.0 (ported from Stonic weather.js)."""
    try:
        resp = requests.get(
            "https://api.met.no/weatherapi/locationforecast/2.0/compact",
            params={"lat": round(float(lat), 4), "lon": round(float(lon), 4)},
            headers={"User-Agent": "MBACopilotPro/4.0 (https://github.com/bashirmba01)"},
            timeout=_TIMEOUT,
        )
    except Exception as exc:
        raise RuntimeError(f"MET Norway request failed: {exc}") from exc
    if resp.status_code >= 400:
        raise RuntimeError(f"MET Norway HTTP {resp.status_code}")
    data = resp.json()
    ts = ((data.get("properties") or {}).get("timeseries")) or []
    if not ts:
        raise RuntimeError("MET Norway returned empty timeseries.")
    entry = ts[0].get("data") or {}
    det = ((entry.get("instant") or {}).get("details")) or {}
    temp = det.get("air_temperature")
    wind_ms = det.get("wind_speed")
    wind_kmh = round(float(wind_ms) * 3.6, 1) if wind_ms is not None else None
    sym = str((((entry.get("next_1_hours") or {}).get("summary") or {}).get("symbol_code")) or "clear").replace("_", " ")
    parts = [f"{city_name}: {temp}°C, {sym}"]
    if wind_kmh is not None:
        parts.append(f"hawa {wind_kmh} km/h")
    return " ".join(parts)


def weather(city: str, cfg: dict | None = None) -> str:
    """Current weather for *city* via Open-Meteo with automatic MET Norway fallback (no key needed)."""
    city = (city or "").strip()
    if not city:
        city = (get(cfg or {}, "location.city", "Quetta") or "Quetta").strip()

    geo = _get_json(
        "https://geocoding-api.open-meteo.com/v1/search",
        {"name": city, "count": 1, "language": "en", "format": "json"},
    )
    results = geo.get("results") or []
    if not results:
        raise RuntimeError(f"Sheher nahi mila: {city!r}")
    place = results[0]
    lat, lon = place["latitude"], place["longitude"]
    name = place.get("name", city)

    try:
        fc = _get_json(
            "https://api.open-meteo.com/v1/forecast",
            {
                "latitude": lat,
                "longitude": lon,
                "current": "temperature_2m,weather_code,wind_speed_10m",
                "daily": "temperature_2m_max,temperature_2m_min",
                "timezone": "auto",
                "forecast_days": 1,
            },
        )
        cur = fc.get("current") or {}
        temp = cur.get("temperature_2m")
        code = cur.get("weather_code")
        wind = cur.get("wind_speed_10m")
        desc = _WEATHER_CODES.get(code, "maloom nahi")
        daily = fc.get("daily") or {}
        hi = (daily.get("temperature_2m_max") or [None])[0]
        lo = (daily.get("temperature_2m_min") or [None])[0]

        parts = [f"{name}: {temp}°C, {desc}"]
        if hi is not None and lo is not None:
            parts.append(f"(aaj max {hi}°C / min {lo}°C)")
        if wind is not None:
            parts.append(f"hawa {wind} km/h")
        # Freshness + source, so a stale reading is never passed off as live.
        observed = str(cur.get("time") or "").replace("T", " ")
        tz = str(fc.get("timezone") or "")
        stamp = " ".join(x for x in (observed, tz) if x)
        parts.append(f"[Open-Meteo{', ' + stamp if stamp else ''}]")
        return " ".join(parts)
    except Exception:
        return _met_norway_weather(lat, lon, name)


def _convert_via_er_api(amount: float, from_cur: str, to_cur: str) -> str:
    """Fallback: open.er-api.com (free, no key, ~160 currencies incl. PKR).

    Frankfurter only carries ECB currencies — PKR (this app's default
    target!) is not among them, so USD->PKR always 404'd there.
    """
    data = _get_json(f"https://open.er-api.com/v6/latest/{from_cur}")
    rates = data.get("rates") or {}
    if data.get("result") != "success" or to_cur not in rates:
        raise RuntimeError(
            f"Currency support nahi: {from_cur} -> {to_cur}. "
            "Sahi code dein, misal USD / EUR / SAR / PKR."
        )
    per_unit = float(rates[to_cur])
    converted = amount * per_unit
    updated = str(data.get("time_last_update_utc") or "").strip()
    stamp = f" [rate: {updated}, exchangerate-api.com]" if updated else ""
    return (
        f"{amount:,.2f} {from_cur} = {converted:,.2f} {to_cur} "
        f"(1 {from_cur} = {per_unit:,.3f} {to_cur}){stamp}"
    )


def convert_currency(amount: float, from_cur: str, to_cur: str = "PKR") -> str:
    """Convert money, no key needed. Frankfurter first, er-api fallback.

    Example: convert_currency(100, "USD") ->
    "100 USD = 27,644.61 PKR (1 USD = 276.446 PKR) [rate: ..., ...]".
    """
    from_cur = (from_cur or "").strip().upper()
    to_cur = (to_cur or "PKR").strip().upper()
    try:
        amount = float(amount)
    except (TypeError, ValueError) as exc:
        raise RuntimeError(f"Raqam samajh nahi aayi: {amount!r}") from exc
    if not from_cur:
        raise RuntimeError("Currency code dein, misal USD / EUR / SAR.")
    if amount < 0:
        raise RuntimeError("Raqam negative nahi ho sakti.")
    if from_cur == to_cur:
        return f"{amount:,.2f} {from_cur} = {amount:,.2f} {to_cur} (same currency)"

    try:
        # frankfurter.app now 301s to frankfurter.dev; use the live host.
        data = _get_json(
            "https://api.frankfurter.dev/v1/latest",
            {"amount": amount, "from": from_cur, "to": to_cur},
        )
        rates = data.get("rates") or {}
        if to_cur not in rates:
            raise RuntimeError(f"Frankfurter me {to_cur} nahi hai")
        converted = float(rates[to_cur])
        per_unit = converted / amount if amount else 0
        rate_date = str(data.get("date") or "").strip()
        stamp = f" [rate date: {rate_date}, frankfurter.dev]" if rate_date else ""
        return (
            f"{amount:,.2f} {from_cur} = {converted:,.2f} {to_cur} "
            f"(1 {from_cur} = {per_unit:,.3f} {to_cur}){stamp}"
        )
    except Exception:
        return _convert_via_er_api(amount, from_cur, to_cur)


_PRAYER_LABELS = [
    ("Fajr", "Fajr"), ("Sunrise", "Tulu-e-aftab"), ("Dhuhr", "Zohar"),
    ("Asr", "Asr"), ("Maghrib", "Maghrib"), ("Isha", "Isha"),
]


def prayer_times(city: str, cfg: dict | None = None,
                 country: str = "Pakistan") -> str:
    """Today's prayer times for *city* via Aladhan (no key needed).

    Uses calculation method 1 (University of Islamic Sciences, Karachi)
    — Pakistan ke liye munasib. Returns Roman Urdu, e.g.
    "Quetta — Fajr 05:12, Zohar 12:30, ...".
    """
    city = (city or "").strip()
    if not city:
        city = (get(cfg or {}, "location.city", "Quetta") or "Quetta").strip()

    data = _get_json(
        "https://api.aladhan.com/v1/timingsByCity",
        {"city": city, "country": country, "method": 1},
    )
    timings = (data.get("data") or {}).get("timings") or {}
    if not timings:
        raise RuntimeError(f"Namaz ke auqat nahi mile: {city!r}")

    shown = []
    for key, label in _PRAYER_LABELS:
        t = timings.get(key, "??:??")
        t = str(t).split(" ")[0]  # "05:12 (PKT)" -> "05:12"
        shown.append(f"{label} {t}")
    hijri = ((data.get("data") or {}).get("date") or {}).get("hijri") or {}
    extra = ""
    if hijri.get("day") and hijri.get("month", {}).get("en"):
        extra = f" ({hijri['day']} {hijri['month']['en']})"
    return f"{city} — " + ", ".join(shown) + extra
