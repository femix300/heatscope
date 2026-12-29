import asyncio
import logging
import math
from collections.abc import Awaitable, Callable
from datetime import UTC, date, datetime, timedelta

import httpx

from app.core.errors import ProviderUnavailableError
from app.integrations.weather.cache import WeatherBaselineCache, baseline_cache_key
from app.integrations.weather.provider import (
    CellTemperature,
    Clock,
    DataMode,
    Provenance,
    TemperatureSummary,
    WeatherRequest,
    summarize,
    utc_now,
    validate_request,
)

logger = logging.getLogger("app.integrations.weather.open_meteo")

Sleep = Callable[[float], Awaitable[None]]

ATTRIBUTION = "Weather data by Open-Meteo.com (CC BY 4.0)"
DATASET = "Open-Meteo Historical Weather API (ERA5)"
MODEL = "era5"
# ERA5 native grid is 0.25 degrees; a live call on 2026-12-28 for Lagos
# (6.5, 3.39) returned the snapped grid point 6.5, 3.5. Recorded in
# provenance so a cell value is never read as a 100 m measurement.
SOURCE_RESOLUTION_METERS = 25_000


class OpenMeteoProvider:
    """Real baseline temperatures from the Open-Meteo archive API.

    The archive grid is far coarser than an analysis grid, so one series at
    the request centroid is the honest real-data resolution; fine spatial
    variation is the hybrid provider's labelled synthetic layer, never
    invented here.
    """

    def __init__(
        self,
        *,
        base_url: str,
        timeout_seconds: float,
        max_retries: int,
        max_days: int = 92,
        max_cells: int = 10_000,
        transport: httpx.AsyncBaseTransport | None = None,
        clock: Clock = utc_now,
        sleep: Sleep = asyncio.sleep,
        cache: WeatherBaselineCache | None = None,
    ) -> None:
        self._base_url = base_url.rstrip("/")
        self._timeout_seconds = timeout_seconds
        self._max_retries = max_retries
        self._max_days = max_days
        self._max_cells = max_cells
        self._transport = transport
        self._clock = clock
        self._sleep = sleep
        self._cache = cache

    async def _fetch_summary(
        self, request: WeatherRequest
    ) -> tuple[TemperatureSummary, bool, datetime]:
        latitude = sum(cell.latitude for cell in request.cells) / len(request.cells)
        longitude = sum(cell.longitude for cell in request.cells) / len(request.cells)
        cache_key = baseline_cache_key(
            MODEL,
            latitude,
            longitude,
            request.start_date,
            request.end_date,
            base_url=self._base_url,
        )
        expected_hours = ((request.end_date - request.start_date).days + 1) * 24
        if self._cache is not None:
            cached = await self._cache.get(cache_key, expected_hours)
            if cached is not None:
                summary, retrieved_at = cached
                return summary, True, retrieved_at
        params = {
            "latitude": f"{latitude:.6f}",
            "longitude": f"{longitude:.6f}",
            "start_date": request.start_date.isoformat(),
            "end_date": request.end_date.isoformat(),
            "hourly": "temperature_2m",
            "temperature_unit": "celsius",
            "models": MODEL,
            "timezone": "UTC",
        }
        last_error: Exception | None = None
        async with httpx.AsyncClient(
            base_url=self._base_url,
            timeout=self._timeout_seconds,
            transport=self._transport,
        ) as client:
            for attempt in range(self._max_retries + 1):
                if attempt:
                    await self._sleep(min(0.5 * 2 ** (attempt - 1), 8.0))
                try:
                    response = await client.get("/v1/archive", params=params)
                except httpx.TransportError as error:
                    last_error = error
                    logger.warning(
                        "open_meteo_transport_error attempt=%s error=%s",
                        attempt,
                        type(error).__name__,
                    )
                    continue
                if response.status_code == 429 or response.status_code >= 500:
                    last_error = ProviderUnavailableError(
                        f"Open-Meteo returned HTTP {response.status_code}."
                    )
                    logger.warning(
                        "open_meteo_transient_status attempt=%s status=%s",
                        attempt,
                        response.status_code,
                    )
                    continue
                if response.status_code != 200:
                    raise ProviderUnavailableError(
                        f"Open-Meteo rejected the request with HTTP {response.status_code}.",
                        retryable=False,
                    )
                summary = self._parse_summary(response, request.start_date, request.end_date)
                retrieved_at = self._clock()
                if self._cache is not None:
                    await self._cache.set(cache_key, summary, retrieved_at)
                return summary, False, retrieved_at
        raise ProviderUnavailableError("Open-Meteo is unavailable after retries.") from last_error

    @staticmethod
    def _parse_summary(
        response: httpx.Response, start_date: date, end_date: date
    ) -> TemperatureSummary:
        try:
            payload = response.json()
            hourly = payload["hourly"]
            units = payload["hourly_units"]["temperature_2m"]
            times = hourly["time"]
            temperatures = hourly["temperature_2m"]
        except (ValueError, KeyError, TypeError) as error:
            raise ProviderUnavailableError(
                "Open-Meteo returned an unexpected response shape.", retryable=False
            ) from error
        # Provenance claims the full requested range in Celsius, so a
        # partial, shifted, or differently-unit-ed series must fail rather
        # than be summarised as if it were complete.
        expected_hours = ((end_date - start_date).days + 1) * 24
        if units != "\u00b0C" or not isinstance(times, list) or not isinstance(temperatures, list):
            raise ProviderUnavailableError(
                "Open-Meteo returned an unexpected response shape.", retryable=False
            )
        if len(times) != expected_hours or len(temperatures) != expected_hours:
            # A short series is the archive still publishing (ERA5 lags
            # real time), so it retries; a malformed or implausible series
            # below fails identically forever and stays terminal.
            raise ProviderUnavailableError(
                "Open-Meteo returned incomplete temperature observations.", retryable=True
            )
        window_start = datetime(start_date.year, start_date.month, start_date.day, tzinfo=UTC)
        values: list[float] = []
        for index, (stamp, value) in enumerate(zip(times, temperatures, strict=True)):
            expected_stamp = (window_start + timedelta(hours=index)).strftime("%Y-%m-%dT%H:%M")
            if stamp != expected_stamp:
                raise ProviderUnavailableError(
                    "Open-Meteo returned observations outside the requested window.",
                    retryable=False,
                )
            if value is None:
                # Null hours are unpublished archive data, not bad data.
                raise ProviderUnavailableError(
                    "Open-Meteo returned incomplete temperature observations.", retryable=True
                )
            if isinstance(value, bool) or not isinstance(value, int | float):
                raise ProviderUnavailableError(
                    "Open-Meteo returned an unexpected response shape.", retryable=False
                )
            try:
                number = float(value)
            except OverflowError as error:
                raise ProviderUnavailableError(
                    "Open-Meteo returned implausible temperature observations.", retryable=False
                ) from error
            if not math.isfinite(number) or not -100.0 <= number <= 70.0:
                raise ProviderUnavailableError(
                    "Open-Meteo returned implausible temperature observations.", retryable=False
                )
            values.append(number)
        return summarize(values)

    async def fetch_cell_temperatures(self, request: WeatherRequest) -> tuple[CellTemperature, ...]:
        validate_request(
            request,
            max_days=self._max_days,
            max_cells=self._max_cells,
            today=self._clock().date(),
        )
        summary, cache_hit, retrieved_at = await self._fetch_summary(request)
        provenance = Provenance(
            provider="open_meteo",
            data_mode=DataMode.REAL,
            dataset=DATASET,
            retrieved_at=retrieved_at,
            start_date=request.start_date,
            end_date=request.end_date,
            contains_synthetic=False,
            source_resolution_meters=SOURCE_RESOLUTION_METERS,
            attribution=ATTRIBUTION,
            cache_hit=cache_hit,
        )
        return tuple(
            CellTemperature(
                cell_index=cell.index,
                longitude=cell.longitude,
                latitude=cell.latitude,
                summary=summary,
                provenance=provenance,
            )
            for cell in request.cells
        )
