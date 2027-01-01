import uuid

import pytest
from pydantic import ValidationError

from app.integrations.weather.provider import DataMode
from app.modules.monitoring.models import ComparisonOperator, MonitoringMetric
from app.modules.monitoring.schemas import MonitoringRuleCreate, MonitoringRuleUpdate


def _payload(**overrides: object) -> dict[str, object]:
    payload: dict[str, object] = {
        "name": "Ikeja heat watch",
        "areaId": str(uuid.uuid4()),
        "thresholdCelsius": 33,
    }
    payload.update(overrides)
    return payload


def test_create_defaults() -> None:
    rule = MonitoringRuleCreate.model_validate(_payload())
    assert rule.metric is MonitoringMetric.MEAN_TEMPERATURE
    assert rule.operator is ComparisonOperator.GT
    assert rule.window_days == 7
    assert rule.data_mode is DataMode.HYBRID
    assert rule.resolution_meters == 500
    assert rule.cooldown_minutes is None
    assert rule.is_active is True
    assert rule.threshold_celsius == 33.0


@pytest.mark.parametrize(
    "overrides",
    [
        {"name": "   "},
        {"thresholdCelsius": -20.1},
        {"thresholdCelsius": 60.1},
        {"thresholdCelsius": "33"},
        {"thresholdCelsius": True},
        {"windowDays": 0},
        {"windowDays": 32},
        {"windowDays": 7.5},
        {"resolutionMeters": 99},
        {"resolutionMeters": 1001},
        {"cooldownMinutes": -1},
        {"cooldownMinutes": 10081},
        {"metric": "median_temperature"},
        {"operator": "eq"},
        {"dataMode": "satellite"},
        {"unknownField": 1},
        {"area_id": str(uuid.uuid4())},
    ],
)
def test_create_validation_rejects(overrides: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        MonitoringRuleCreate.model_validate(_payload(**overrides))


def test_update_rejects_empty_and_explicit_null() -> None:
    with pytest.raises(ValidationError):
        MonitoringRuleUpdate.model_validate({})
    with pytest.raises(ValidationError):
        MonitoringRuleUpdate.model_validate({"name": None})
    with pytest.raises(ValidationError):
        MonitoringRuleUpdate.model_validate({"thresholdCelsius": "34"})
    update = MonitoringRuleUpdate.model_validate({"isActive": False})
    assert update.is_active is False


def test_create_rejects_explicit_null_cooldown() -> None:
    with pytest.raises(ValidationError, match="cooldown_minutes must not be null"):
        MonitoringRuleCreate.model_validate(_payload(cooldownMinutes=None))


def test_name_length_is_checked_after_trimming() -> None:
    padded = "  " + "a" * 120 + "  "
    assert MonitoringRuleCreate.model_validate(_payload(name=padded)).name == "a" * 120
    assert MonitoringRuleUpdate.model_validate({"name": padded}).name == "a" * 120
    with pytest.raises(ValidationError):
        MonitoringRuleCreate.model_validate(_payload(name=" " + "a" * 121 + " "))
    with pytest.raises(ValidationError):
        MonitoringRuleUpdate.model_validate({"name": "a" * 121})
