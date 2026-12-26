import pytest
from pydantic import ValidationError

from app.modules.areas.schemas import AreaCreate, AreaUpdate
from tests.factories import make_polygon


def test_create_trims_name() -> None:
    payload = AreaCreate(name="  Ikeja study area  ", geometry=make_polygon())
    assert payload.name == "Ikeja study area"


@pytest.mark.parametrize("name", ["", "   ", "Ikeja\x00study", "Ikeja\nstudy", "Ikeja\tstudy"])
def test_create_rejects_blank_and_control_character_names(name: str) -> None:
    with pytest.raises(ValidationError):
        AreaCreate(name=name, geometry=make_polygon())


def test_update_accepts_single_field() -> None:
    assert AreaUpdate(name="Renamed").name == "Renamed"
    assert AreaUpdate(geometry=make_polygon()).geometry == make_polygon()


def test_update_rejects_empty_patch() -> None:
    with pytest.raises(ValidationError):
        AreaUpdate()


@pytest.mark.parametrize(
    "payload",
    [
        {"name": None},
        {"geometry": None},
        {"name": None, "geometry": make_polygon()},
        {"name": "Renamed", "geometry": None},
    ],
)
def test_update_rejects_explicit_nulls(payload: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        AreaUpdate.model_validate(payload)
