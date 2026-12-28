from dataclasses import replace

from app.core.errors import ProviderUnavailableError
from app.integrations.weather.open_meteo import OpenMeteoProvider
from app.integrations.weather.provider import (
    CellTemperature,
    Clock,
    DataMode,
    Provenance,
    WeatherRequest,
    utc_now,
    validate_request,
)
from app.integrations.weather.synthetic import SyntheticWeatherProvider


class HybridWeatherProvider:
    """Real baseline plus labelled synthetic spatial variation per cell.

    If Open-Meteo is down this fails with the provider error. There is no
    silent synthetic fallback: quietly replacing real data with modelled
    data would break the honesty rule the provenance exists to protect.
    """

    def __init__(
        self,
        *,
        real: OpenMeteoProvider,
        synthetic: SyntheticWeatherProvider,
        max_days: int = 92,
        max_cells: int = 10_000,
        clock: Clock = utc_now,
    ) -> None:
        self._real = real
        self._synthetic = synthetic
        self._max_days = max_days
        self._max_cells = max_cells
        self._clock = clock

    async def fetch_cell_temperatures(self, request: WeatherRequest) -> tuple[CellTemperature, ...]:
        validate_request(
            request,
            max_days=self._max_days,
            max_cells=self._max_cells,
            today=self._clock().date(),
        )
        baseline = await self._real.fetch_cell_temperatures(request)
        cells_by_index = {cell.index: cell for cell in request.cells}
        if {cell.cell_index for cell in baseline} != set(cells_by_index) or len(baseline) != len(
            request.cells
        ):
            raise ProviderUnavailableError(
                "Real provider returned an incomplete set of cells.", retryable=False
            )
        results: list[CellTemperature] = []
        for cell_temperature in baseline:
            cell = cells_by_index[cell_temperature.cell_index]
            offset = self._synthetic.spatial_offset_celsius(cell)
            provenance: Provenance = replace(
                cell_temperature.provenance,
                provider="hybrid",
                data_mode=DataMode.HYBRID,
                dataset=(f"{cell_temperature.provenance.dataset} + {self._synthetic.dataset}"),
                # retrieved_at stays the baseline's: on a cache hit that is
                # when the real data was fetched, not when this ran.
                contains_synthetic=True,
                synthetic_seed=self._synthetic.seed,
                synthetic_version=self._synthetic.version,
            )
            results.append(
                replace(
                    cell_temperature,
                    summary=cell_temperature.summary.shifted(offset),
                    provenance=provenance,
                )
            )
        return tuple(results)
