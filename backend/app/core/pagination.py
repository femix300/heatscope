import math
from dataclasses import dataclass
from typing import Annotated

from fastapi import Query
from pydantic import BaseModel, Field

MAX_PAGE_LIMIT = 100
DEFAULT_PAGE_LIMIT = 20
# Bounded so (page - 1) * limit can never overflow a Postgres int8 offset.
MAX_PAGE = 1_000_000


class PaginationParams(BaseModel):
    page: int = Field(default=1, ge=1, le=MAX_PAGE)
    limit: int = Field(default=DEFAULT_PAGE_LIMIT, ge=1, le=MAX_PAGE_LIMIT)

    @property
    def offset(self) -> int:
        return (self.page - 1) * self.limit


@dataclass(frozen=True)
class PaginationMeta:
    page: int
    limit: int
    total: int

    @property
    def total_pages(self) -> int:
        if self.total == 0:
            return 0
        return math.ceil(self.total / self.limit)

    def as_dict(self) -> dict[str, int]:
        return {
            "page": self.page,
            "limit": self.limit,
            "total": self.total,
            "totalPages": self.total_pages,
        }


def pagination_meta(params: PaginationParams, total: int) -> PaginationMeta:
    return PaginationMeta(page=params.page, limit=params.limit, total=total)


def get_pagination_params(
    page: Annotated[
        int,
        Query(ge=1, le=MAX_PAGE, description="Page number, starting at 1.", examples=[1]),
    ] = 1,
    limit: Annotated[
        int,
        Query(
            ge=1,
            le=MAX_PAGE_LIMIT,
            description="Maximum items per page.",
            examples=[20],
        ),
    ] = DEFAULT_PAGE_LIMIT,
) -> PaginationParams:
    return PaginationParams(page=page, limit=limit)
