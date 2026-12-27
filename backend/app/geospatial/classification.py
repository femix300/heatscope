import math
from dataclasses import dataclass
from enum import StrEnum

from app.core.errors import ValidationAppError


class HeatBand(StrEnum):
    LOW = "low"
    MODERATE = "moderate"
    HIGH = "high"
    VERY_HIGH = "very_high"


@dataclass(frozen=True)
class HeatThresholds:
    moderate_celsius: float
    high_celsius: float
    very_high_celsius: float

    def __post_init__(self) -> None:
        values = (self.moderate_celsius, self.high_celsius, self.very_high_celsius)
        if not all(math.isfinite(value) for value in values):
            raise ValidationAppError("Heat thresholds must be finite.")
        if not values[0] < values[1] < values[2]:
            raise ValidationAppError("Heat thresholds must be strictly increasing.")


def classify_temperature(temperature_celsius: float, thresholds: HeatThresholds) -> HeatBand:
    """Band edges are inclusive at the bottom: exactly 30 is Moderate."""
    if not math.isfinite(temperature_celsius):
        raise ValidationAppError("Temperature must be finite to classify.")
    if temperature_celsius < thresholds.moderate_celsius:
        return HeatBand.LOW
    if temperature_celsius < thresholds.high_celsius:
        return HeatBand.MODERATE
    if temperature_celsius < thresholds.very_high_celsius:
        return HeatBand.HIGH
    return HeatBand.VERY_HIGH
