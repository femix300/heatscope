import asyncio
import logging
import math
from collections.abc import Awaitable, Callable

import httpx

from app.core.errors import ProviderUnavailableError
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
    ) -> None:
        self._base_url = base_url.rstrip("/")
        self._timeout_seconds = timeout_seconds
        self._max_retries = max_retries
        self._max_days = max_days
        self._max_cells = max_cells
        self._transport = transport
        self._clock = clock
        self._sleep = sleep

    async def _fetch_summary(self, request: WeatherRequest) -> TemperatureSummary:
        latitude = sum(cell.latitude for cell in request.cells) / len(request.cells)
        longitude = sum(cell.longitude for cell in request.cells) / len(request.cells)
        params = {
            "latitude": f"{latitude:.6f}",
            "longitude": f"{longitude:.6f}",
            "start_date": request.start_date.isoformat(),
            "end_date": request.end_date.isoformat(),
            "hourly": "temperature_2m",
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
                        f"Open-Meteo rejected the request with HTTP {response.status_code}."
                    )
                return self._parse_summary(response)
        raise ProviderUnavailableError("Open-Meteo is unavailable after retries.") from last_error

    @staticmethod
    def _parse_summary(response: httpx.Response) -> TemperatureSummary:
        try:
            payload = response.json()
            hourly = payload["hourly"]
            times = hourly["time"]
            temperatures = hourly["temperature_2m"]
        except (ValueError, KeyError, TypeError) as error:
            raise ProviderUnavailableError(
                "Open-Meteo returned an unexpected response shape."
            ) from error
        if (
            not isinstance(times, list)
            or not isinstance(temperatures, list)
            or len(times) != len(temperatures)
            or not temperatures
        ):
            raise ProviderUnavailableError("Open-Meteo returned no temperature observations.")
        values: list[float] = []
        for value in temperatures:
            if (
                not isinstance(value, int | float)
                or isinstance(value, bool)
                or not math.isfinite(value)
            ):
                raise ProviderUnavailableError(
                    "Open-Meteo returned incomplete temperature observations."
                )
            values.append(float(value))
        return summarize(values)

    async def fetch_cell_temperatures(self, request: WeatherRequest) -> tuple[CellTemperature, ...]:
        validate_request(request, max_days=self._max_days, max_cells=self._max_cells)
        summary = await self._fetch_summary(request)
        provenance = Provenance(
            provider="open_meteo",
            data_mode=DataMode.REAL,
            dataset=DATASET,
            retrieved_at=self._clock(),
            start_date=request.start_date,
            end_date=request.end_date,
            contains_synthetic=False,
            attribution=ATTRIBUTION,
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
