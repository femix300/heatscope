import uuid

import pytest

from app.core.errors import InvalidGeometryError, NotFoundError
from app.core.pagination import PaginationParams
from app.modules.areas.service import AreaService
from tests.factories import make_bowtie_polygon, make_polygon
from tests.unit.fakes import FakeAreaRepository, FakeUnitOfWork


@pytest.fixture
def service() -> AreaService:
    return AreaService(
        areas=FakeAreaRepository(),
        unit_of_work=FakeUnitOfWork(),
        max_vertices=1000,
        max_area_km2=2500,
    )


async def test_create_and_read_own_area(service: AreaService) -> None:
    owner = uuid.uuid4()
    created = await service.create_area(owner, "Ikeja study area", make_polygon())
    fetched = await service.get_area(owner, created.id)
    assert fetched.name == "Ikeja study area"
    assert fetched.geometry["type"] == "Polygon"
    assert fetched.area_km2 > 0


async def test_other_users_area_is_not_found(service: AreaService) -> None:
    owner, other = uuid.uuid4(), uuid.uuid4()
    created = await service.create_area(owner, "Ikeja study area", make_polygon())
    with pytest.raises(NotFoundError):
        await service.get_area(other, created.id)
    with pytest.raises(NotFoundError):
        await service.update_area(other, created.id, "Renamed", None)
    with pytest.raises(NotFoundError):
        await service.delete_area(other, created.id)


async def test_list_only_returns_own_areas(service: AreaService) -> None:
    owner, other = uuid.uuid4(), uuid.uuid4()
    await service.create_area(owner, "Mine", make_polygon())
    await service.create_area(other, "Theirs", make_polygon())
    results, total = await service.list_areas(owner, PaginationParams(), "-createdAt")
    assert total == 1
    assert [result.name for result in results] == ["Mine"]


async def test_invalid_geometry_is_rejected_on_create_and_update(
    service: AreaService,
) -> None:
    owner = uuid.uuid4()
    with pytest.raises(InvalidGeometryError):
        await service.create_area(owner, "Bad", make_bowtie_polygon())
    created = await service.create_area(owner, "Good", make_polygon())
    with pytest.raises(InvalidGeometryError):
        await service.update_area(owner, created.id, None, make_bowtie_polygon())
