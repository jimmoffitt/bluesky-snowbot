"""
Open-Meteo API client for snow data.

Fetches snowfall, snow depth, temperature, and wind data for a given
lat/lon coordinate. Uses the free Open-Meteo API (no key required).

API docs: https://open-meteo.com/en/docs

Usage:
    from snowbot.snow.client import SnowClient
    data = SnowClient().fetch(lat=39.6433, lon=-106.3781)
"""

from __future__ import annotations

import logging
from typing import Optional

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

logger = logging.getLogger(__name__)

BASE_URL = "https://api.open-meteo.com/v1/forecast"

# Hourly variables — current conditions + 72h accumulation history
HOURLY_VARS = [
    "temperature_2m",
    "snow_depth",
    "snowfall",
    "wind_speed_10m",
    "wind_gusts_10m",
    "weather_code",
    "visibility",
]

# Daily variables — 3-day history + 7-day forecast
DAILY_VARS = [
    "snowfall_sum",
    "temperature_2m_max",
    "temperature_2m_min",
    "weather_code",
    "precipitation_sum",
    "wind_speed_10m_max",
]

# Snowfall for US resorts comes from NOAA's National Blend of Models (NBM),
# which turns precipitation into snow with a realistic snow-to-liquid ratio.
# Open-Meteo's default model uses a fixed ~7:1, which undercounts mountain
# snow badly: over Dec 3–6, 2026 Snowbird reported 24", the default model
# had 7.9" and NBM 18.9" (all models agreed on ~1.2" of water). NBM covers
# the lower 48 only, so everywhere else keeps the default model's snowfall.
NBM_MODEL = "ncep_nbm_conus"
NBM_HOURLY = "snowfall"
NBM_DAILY = "snowfall_sum"


def in_nbm_conus(lat: float, lon: float, country: str = "US") -> bool:
    """True for a US point in the lower 48 (NBM CONUS); False for AK, HI and abroad."""
    return country == "US" and 24.0 <= lat <= 50.0 and -125.5 <= lon <= -66.0


def overlay_snowfall(base: dict, nbm: dict) -> bool:
    """
    Replace base's hourly snowfall and daily snowfall_sum with NBM's, matched
    by timestamp; a missing NBM value keeps the base value. Marks base with
    "snowfall_model". Returns True if anything was replaced.
    """
    replaced = False
    for section, var in (("hourly", NBM_HOURLY), ("daily", NBM_DAILY)):
        b, n = base.get(section) or {}, nbm.get(section) or {}
        if var not in b or var not in n:
            continue
        by_time = {t: v for t, v in zip(n.get("time", []), n[var]) if v is not None}
        values = list(b[var])
        for i, t in enumerate(b.get("time", [])):
            if t in by_time:
                values[i] = by_time[t]
                replaced = True
        b[var] = values
    if replaced:
        base["snowfall_model"] = NBM_MODEL
    return replaced


# Fail fast and retry: from the Pi, connections to Open-Meteo sometimes stall
# in the TCP/TLS handshake while the next attempt succeeds right away.
CONNECT_TIMEOUT = 4    # seconds to establish the connection
READ_TIMEOUT    = 8    # seconds to wait for the response
RETRIES         = 2    # extra attempts after the first (3 tries in all)
BACKOFF         = 0.5  # seconds; waits 0.5s, then 1s between tries


def _make_session() -> requests.Session:
    """A keep-alive session that retries stalled connects/reads and 5xx replies."""
    retry = Retry(
        total=RETRIES, connect=RETRIES, read=RETRIES, status=RETRIES,
        backoff_factor=BACKOFF,
        status_forcelist=(429, 500, 502, 503, 504),
        allowed_methods=frozenset({"GET"}),
        raise_on_status=False,
    )
    session = requests.Session()
    session.mount("https://", HTTPAdapter(max_retries=retry))
    return session


class SnowClient:
    """
    Thin wrapper around Open-Meteo's forecast API.
    Returns raw dicts; SnowService is responsible for interpretation.
    """

    def __init__(self) -> None:
        self._session = _make_session()

    def fetch(self, lat: float, lon: float, past_days: int = 3, nbm: bool = False) -> dict:
        """
        Fetch current conditions + past 3 days of hourly data for lat/lon.

        Returns the raw Open-Meteo JSON response dict.
        Raises requests.RequestException on network errors.
        """
        params = {
            "latitude":       round(lat, 4),
            "longitude":      round(lon, 4),
            "hourly":         ",".join(HOURLY_VARS),
            "daily":          ",".join(DAILY_VARS),
            "past_days":      past_days,
            "forecast_days":  8,   # today + 7 days ahead
            "timezone":       "auto",
        }
        resp = self._session.get(BASE_URL, params=params,
                                 timeout=(CONNECT_TIMEOUT, READ_TIMEOUT))
        resp.raise_for_status()
        data = resp.json()
        logger.debug("[client] Fetched Open-Meteo data for (%.4f, %.4f)", lat, lon)
        if nbm:
            self._apply_nbm([data], [(lat, lon)], past_days, (CONNECT_TIMEOUT, READ_TIMEOUT))
        return data

    def fetch_many(self, coords: list[tuple[float, float]], past_days: int = 3,
                   timeout: tuple[float, float] = (6, 45),
                   nbm: Optional[list[bool]] = None) -> list[dict]:
        """
        Fetch the same data as fetch() for several locations in one request.
        Returns one response dict per coordinate, in order. Used by the
        background refresh, which can afford a longer timeout than a user.
        nbm: per coordinate, whether to take snowfall from NBM (one more request).
        """
        params = {
            "latitude":       ",".join(f"{lat:.4f}" for lat, _ in coords),
            "longitude":      ",".join(f"{lon:.4f}" for _, lon in coords),
            "hourly":         ",".join(HOURLY_VARS),
            "daily":          ",".join(DAILY_VARS),
            "past_days":      past_days,
            "forecast_days":  8,
            "timezone":       "auto",
        }
        resp = self._session.get(BASE_URL, params=params, timeout=timeout)
        resp.raise_for_status()
        data = resp.json()
        results = data if isinstance(data, list) else [data]
        if len(results) != len(coords):
            raise ValueError(f"Open-Meteo returned {len(results)} results for {len(coords)} locations")
        if nbm and any(nbm):
            picked = [i for i, use in enumerate(nbm) if use]
            self._apply_nbm([results[i] for i in picked], [coords[i] for i in picked],
                            past_days, timeout)
        return results

    def _apply_nbm(self, results: list[dict], coords: list[tuple[float, float]],
                   past_days: int, timeout) -> None:
        """
        Overlay NBM snowfall onto these responses, in one request. If NBM
        fails, the default model's snowfall stays and a warning is logged.
        """
        params = {
            "latitude":       ",".join(f"{lat:.4f}" for lat, _ in coords),
            "longitude":      ",".join(f"{lon:.4f}" for _, lon in coords),
            "hourly":         NBM_HOURLY,
            "daily":          NBM_DAILY,
            "models":         NBM_MODEL,
            "past_days":      past_days,
            "forecast_days":  8,
            "timezone":       "auto",
        }
        try:
            resp = self._session.get(BASE_URL, params=params, timeout=timeout)
            resp.raise_for_status()
            data = resp.json()
            nbms = data if isinstance(data, list) else [data]
            if len(nbms) != len(coords):
                raise ValueError(f"NBM returned {len(nbms)} results for {len(coords)} locations")
        except Exception as exc:
            logger.warning("[client] NBM snowfall for %d location(s) failed, default model kept: %s",
                           len(coords), exc)
            return
        for base, n in zip(results, nbms):
            overlay_snowfall(base, n)

    @staticmethod
    def extract_current_index(data: dict) -> int:
        """
        Returns the index into the hourly arrays that corresponds to the
        most recent completed hour.
        """
        from datetime import datetime, timezone
        times = data.get("hourly", {}).get("time", [])
        if not times:
            return 0
        now_str = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:00")
        # Find the last entry at or before now
        for i in range(len(times) - 1, -1, -1):
            if times[i] <= now_str:
                return i
        return 0

    @staticmethod
    def sum_snowfall_hours(data: dict, current_idx: int, hours_back: int) -> float:
        """Sum snowfall (cm) over the past N hours ending at current_idx."""
        snowfall = data.get("hourly", {}).get("snowfall", [])
        start = max(0, current_idx - hours_back + 1)
        values = [v for v in snowfall[start:current_idx + 1] if v is not None]
        return round(sum(values), 1)
