import hashlib
import math
from datetime import UTC, date, datetime, time, timedelta

from app.integrations.weather.provider import (
    CellRef,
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


class SyntheticWeatherProvider:
    """Deterministic modelled temperatures. Never presented as measurements.

    The baseline is an analytic diurnal/seasonal model at the request
    centroid; each cell then gets a seeded spatial offset. Same seed,
    version, cells, and dates always produce identical output, which is
    what makes retries and tests reproducible.
    """

    def __init__(
        self,
        *,
        seed: int,
        version: int,
        max_days: int = 92,
        max_cells: int = 10_000,
        clock: Clock = utc_now,
    ) -> None:
        self._seed = seed
        self._version = version
        self._max_days = max_days
        self._max_cells = max_cells
        self._clock = clock

    @property
    def seed(self) -> int:
        return self._seed

    @property
    def version(self) -> int:
        return self._version

    @property
    def dataset(self) -> str:
        return f"heatscope-synthetic-v{self._version}"

    def spatial_offset_celsius(self, cell: CellRef) -> float:
        # A smooth field gives neighbouring cells similar offsets; the seeded
        # hash adds fine variation that is stable per location.
        smooth = (
            1.1
            * math.sin(math.radians(cell.longitude) * 40 + self._seed % 7)
            * math.cos(math.radians(cell.latitude) * 40)
        )
        longitude = cell.longitude if cell.longitude != 0 else 0.0
        latitude = cell.latitude if cell.latitude != 0 else 0.0
        digest = hashlib.sha256(
            f"{self._seed}:{self._version}:{longitude:.6f}:{latitude:.6f}".encode()
        ).digest()
        jitter = (int.from_bytes(digest[:4], "big") / 2**32 - 0.5) * 1.5
        return round(max(-3.0, min(3.0, smooth + jitter)), 4)

    def _baseline_summary(
        self, latitude: float, longitude: float, start: date, end: date
    ) -> TemperatureSummary:
        values: list[float] = []
        current = datetime.combine(start, time.min, tzinfo=UTC)
        finish = datetime.combine(end + timedelta(days=1), time.min, tzinfo=UTC)
        # Solar time shifts with longitude, so the diurnal peak tracks place.
        solar_offset_hours = longitude / 15.0
        while current < finish:
            day_of_year = current.timetuple().tm_yday
            # Amplitude scales with latitude so the seasonal term is
            # continuous across the equator instead of flipping sign there.
            seasonal = (
                2.5
                * math.sin(math.radians(latitude))
                * math.sin(2 * math.pi * (day_of_year - 100) / 365.25)
            )
            local_hour = (current.hour + solar_offset_hours) % 24
            diurnal = 4.0 * math.sin(2 * math.pi * (local_hour - 9) / 24)
            latitude_effect = -0.12 * abs(latitude)
            values.append(29.0 + latitude_effect + seasonal + diurnal)
            current += timedelta(hours=1)
        return summarize(values)

    async def fetch_cell_temperatures(self, request: WeatherRequest) -> tuple[CellTemperature, ...]:
        validate_request(
            request,
            max_days=self._max_days,
            max_cells=self._max_cells,
            today=self._clock().date(),
        )
        centroid_latitude = sum(cell.latitude for cell in request.cells) / len(request.cells)
        centroid_longitude = sum(cell.longitude for cell in request.cells) / len(request.cells)
        baseline = self._baseline_summary(
            centroid_latitude, centroid_longitude, request.start_date, request.end_date
        )
        provenance = Provenance(
            provider="synthetic",
            data_mode=DataMode.SYNTHETIC,
            dataset=self.dataset,
            retrieved_at=self._clock(),
            start_date=request.start_date,
            end_date=request.end_date,
            contains_synthetic=True,
            synthetic_seed=self._seed,
            synthetic_version=self._version,
        )
        return tuple(
            CellTemperature(
                cell_index=cell.index,
                longitude=cell.longitude,
                latitude=cell.latitude,
                summary=baseline.shifted(self.spatial_offset_celsius(cell)),
                provenance=provenance,
            )
            for cell in request.cells
        )
