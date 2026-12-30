import pytest
from pydantic import ValidationError

from app.modules.analyses.schemas import AnalysisStatistics

_STATISTICS = {
    "meanCelsius": 32.4,
    "minCelsius": 28.1,
    "maxCelsius": 37.9,
    "cellCount": 42,
    "bandCounts": {"low": 5, "moderate": 12, "high": 17, "veryHigh": 8},
}


def test_statistics_without_recorded_thresholds_read_as_null() -> None:
    # Analyses completed before thresholds were recorded must not be
    # dressed up with the current defaults.
    statistics = AnalysisStatistics.model_validate(_STATISTICS)
    assert statistics.heat_thresholds is None
    dumped = statistics.model_dump(by_alias=True, mode="json")
    assert dumped["heatThresholds"] is None


def test_statistics_round_trip_recorded_thresholds() -> None:
    statistics = AnalysisStatistics.model_validate(
        {
            **_STATISTICS,
            "heatThresholds": {
                "moderateCelsius": 28.5,
                "highCelsius": 31.25,
                "veryHighCelsius": 34.0,
            },
        }
    )
    assert statistics.heat_thresholds is not None
    assert statistics.heat_thresholds.moderate_celsius == 28.5
    dumped = statistics.model_dump(by_alias=True, mode="json")
    assert dumped["heatThresholds"] == {
        "moderateCelsius": 28.5,
        "highCelsius": 31.25,
        "veryHighCelsius": 34.0,
    }


def test_statistics_reject_non_increasing_thresholds() -> None:
    with pytest.raises(ValidationError):
        AnalysisStatistics.model_validate(
            {
                **_STATISTICS,
                "heatThresholds": {
                    "moderateCelsius": 33.0,
                    "highCelsius": 33.0,
                    "veryHighCelsius": 36.0,
                },
            }
        )
