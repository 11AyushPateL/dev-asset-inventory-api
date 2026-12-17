"""Request and response schemas.

``extra="forbid"`` is deliberate: unknown fields are rejected with 422 rather than
silently dropped, so a client typo cannot masquerade as a successful write.
"""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, IPvAnyAddress

AssetClass = Literal["server", "workstation", "network", "mobile", "cloud", "other"]

TAG_PATTERN = r"^[A-Za-z0-9][A-Za-z0-9._-]*$"


class AssetCreate(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    tag: str = Field(
        min_length=3,
        max_length=64,
        pattern=TAG_PATTERN,
        description="Stable inventory identifier, e.g. SRV-DC01.",
    )
    hostname: str = Field(min_length=1, max_length=253)
    asset_class: AssetClass = "other"
    owner: str = Field(default="", max_length=120)
    criticality: int = Field(default=2, ge=1, le=4, description="1 = low, 4 = business critical.")
    ip_address: IPvAnyAddress | None = None


class AssetUpdate(BaseModel):
    """Partial update. Only supplied fields are changed."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    hostname: str | None = Field(default=None, min_length=1, max_length=253)
    asset_class: AssetClass | None = None
    owner: str | None = Field(default=None, max_length=120)
    criticality: int | None = Field(default=None, ge=1, le=4)
    ip_address: IPvAnyAddress | None = None


class Asset(AssetCreate):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, from_attributes=True)

    id: int
    created_at: datetime
    updated_at: datetime


class AssetPage(BaseModel):
    items: list[Asset]
    total: int
    limit: int
    offset: int


class HealthResponse(BaseModel):
    status: Literal["ok"]
    version: str
    assets: int
