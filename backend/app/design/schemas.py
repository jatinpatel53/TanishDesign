"""The design document stored in project_revisions.design_data (schema_version 1).

Geometry is in metres, rounded to the millimetre on the way in, and kept as JSON numbers: the
plan-view checks are floating-point with a fixed tolerance (see geometry.EPS), unlike money and
catalogue values, which stay exact decimals.
"""

import uuid
from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, Field, field_validator, model_validator

from app.api.schemas import StrictIn

MAX_ROOFS = 20
MAX_VERTICES = 64
MAX_OBSTACLES = 100
MAX_MODULES = 5000
COORD_LIMIT = 10_000.0  # metres from the origin; far beyond any rooftop
ID = r"^[A-Za-z0-9_-]{1,40}$"


def _mm(v: float) -> float:
    return round(v, 3)


Coord = Annotated[
    float, Field(ge=-COORD_LIMIT, le=COORD_LIMIT, allow_inf_nan=False), AfterValidator(_mm)
]
Length = Annotated[float, Field(ge=0, le=1000, allow_inf_nan=False), AfterValidator(_mm)]
Point = tuple[Coord, Coord]
Outline = Annotated[list[Point], Field(min_length=3, max_length=MAX_VERTICES)]
ObstacleKind = Literal["vent", "water_tank", "skylight", "staircase", "parapet", "shade", "other"]


class ModuleSpec(StrictIn):
    """A catalogue module (product_id and spec_version_id set) takes its size and power from that
    approved datasheet version on every save; a generic module carries the values typed in."""

    product_id: uuid.UUID | None = None
    spec_version_id: uuid.UUID | None = None
    name: str | None = Field(default=None, max_length=200)
    # Long side and short side of the module, in metres.
    length_m: Annotated[float, Field(gt=0.2, le=5, allow_inf_nan=False), AfterValidator(_mm)]
    width_m: Annotated[float, Field(gt=0.2, le=5, allow_inf_nan=False), AfterValidator(_mm)]
    power_w: Annotated[float, Field(gt=0, le=2000, allow_inf_nan=False)] | None = None


class LayoutSpec(StrictIn):
    orientation: Literal["portrait", "landscape"] = "portrait"
    angle_deg: Annotated[float, Field(ge=-180, le=180, allow_inf_nan=False)] = 0.0
    gap_x_m: Annotated[float, Field(ge=0, le=20, allow_inf_nan=False), AfterValidator(_mm)] = 0.02
    gap_y_m: Annotated[float, Field(ge=0, le=20, allow_inf_nan=False), AfterValidator(_mm)] = 0.02


class ObstacleIn(StrictIn):
    id: str = Field(pattern=ID)
    name: str | None = Field(default=None, max_length=100)
    kind: ObstacleKind = "other"
    outline: Outline
    clearance_m: Length = 0.0


class RoofIn(StrictIn):
    id: str = Field(pattern=ID)
    name: str = Field(min_length=1, max_length=100)
    outline: Outline
    tilt_deg: Annotated[float, Field(ge=0, le=90, allow_inf_nan=False)] | None = None
    azimuth_deg: Annotated[float, Field(ge=0, le=360, allow_inf_nan=False)] | None = None
    # No default: the fire-access setback is a safety rule that the designer must set.
    setback_m: Length | None = None
    obstacles: Annotated[list[ObstacleIn], Field(max_length=MAX_OBSTACLES)] = []
    layout: LayoutSpec = Field(default_factory=LayoutSpec)
    modules: Annotated[list[Point], Field(max_length=MAX_MODULES)] = []

    @field_validator("obstacles")
    @classmethod
    def _unique_obstacles(cls, v: list[ObstacleIn]) -> list[ObstacleIn]:
        if len({o.id for o in v}) != len(v):
            raise ValueError("obstacle ids must be unique within a roof")
        return v


class Basemap(StrictIn):
    """Imagery traced under the plan. Satellite: a pinned latitude and longitude shown at plan
    point (x, y); the tiles themselves are never stored (provider terms). Image: an uploaded
    site photo whose top-left corner is at (x, y), width_m wide on the ground."""

    source: Literal["satellite", "image"]
    lat: Annotated[float, Field(ge=-85, le=85, allow_inf_nan=False)] | None = None
    lon: Annotated[float, Field(ge=-180, le=180, allow_inf_nan=False)] | None = None
    file_id: uuid.UUID | None = None
    width_m: (
        Annotated[float, Field(ge=1, le=2000, allow_inf_nan=False), AfterValidator(_mm)] | None
    ) = None
    # Picture height divided by width.
    aspect: Annotated[float, Field(gt=0.01, le=100, allow_inf_nan=False)] | None = None
    x: Coord = 0.0
    y: Coord = 0.0
    rotation_deg: Annotated[float, Field(ge=-180, le=180, allow_inf_nan=False)] = 0.0
    opacity: Annotated[float, Field(ge=0.1, le=1, allow_inf_nan=False)] = 1.0
    locked: bool = False

    @model_validator(mode="after")
    def _complete(self) -> "Basemap":
        if self.source == "satellite" and (self.lat is None or self.lon is None):
            raise ValueError("satellite imagery needs a latitude and longitude")
        if self.source == "image" and (
            self.file_id is None or self.width_m is None or self.aspect is None
        ):
            raise ValueError("an uploaded image needs its file, width and aspect")
        return self


class DesignIn(StrictIn):
    schema_version: Literal[1] = 1
    units: Literal["m"] = "m"
    module: ModuleSpec | None = None
    roofs: Annotated[list[RoofIn], Field(max_length=MAX_ROOFS)] = []
    basemap: Basemap | None = None

    @field_validator("roofs")
    @classmethod
    def _unique_roofs(cls, v: list[RoofIn]) -> list[RoofIn]:
        if len({r.id for r in v}) != len(v):
            raise ValueError("roof ids must be unique")
        if sum(len(r.modules) for r in v) > MAX_MODULES:
            raise ValueError(f"a design can hold at most {MAX_MODULES} modules")
        return v


class DesignPut(StrictIn):
    lock_version: int = Field(ge=1)
    design: DesignIn


class Issue(BaseModel):
    code: str
    message: str
    roof_id: str | None = None
    obstacle_id: str | None = None
    module_index: int | None = None


class RoofSummary(BaseModel):
    id: str
    name: str
    area_m2: float
    module_count: int
    capacity_kwp: float | None


class Analysis(BaseModel):
    module_count: int
    capacity_kwp: float | None
    roof_area_m2: float
    module_area_m2: float
    roofs: list[RoofSummary]
    issues: list[Issue]
    issue_count: int


class DesignOut(BaseModel):
    project_id: uuid.UUID
    revision_number: int
    lock_version: int
    editable: bool
    design: DesignIn
    analysis: Analysis
