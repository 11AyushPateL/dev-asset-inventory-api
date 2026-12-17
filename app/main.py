"""Asset inventory API.

A small, deliberately boring service: SQLite storage, Pydantic validation, and a
handful of REST endpoints. The interesting part is what is *not* there - no string
interpolation into SQL, no CORS wildcard, no debug mode, no implicit field
coercion, no secrets in code.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from contextlib import asynccontextmanager
from typing import Annotated

from fastapi import Depends, FastAPI, HTTPException, Query, Response, status

from .config import get_settings
from .models import (
    Asset,
    AssetClass,
    AssetCreate,
    AssetPage,
    AssetUpdate,
    HealthResponse,
)
from .store import (
    DuplicateTagError,
    connect,
    count_assets,
    create_asset,
    delete_asset,
    get_asset,
    init_db,
    list_assets,
    update_asset,
)

settings = get_settings()


@asynccontextmanager
async def lifespan(_: FastAPI):
    # Read configuration at startup, not import time, so tests can redirect the
    # database with an environment variable.
    config = get_settings()
    connection = connect(config.db_path)
    try:
        init_db(connection)
    finally:
        connection.close()
    yield


app = FastAPI(
    title=settings.api_title,
    version=settings.api_version,
    description=(
        "Minimal asset inventory with validated writes and parameterised SQL. "
        "Part of a documented, tested service skeleton."
    ),
    lifespan=lifespan,
)


@app.middleware("http")
async def add_security_headers(request, call_next):
    """Baseline hardening headers. No CORS is configured on purpose."""
    response = await call_next(request)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "no-referrer")
    response.headers.setdefault("Cache-Control", "no-store")
    return response


def get_connection() -> Iterator[sqlite3.Connection]:
    connection = connect(get_settings().db_path)
    try:
        yield connection
    finally:
        connection.close()


Connection = Annotated[sqlite3.Connection, Depends(get_connection)]


def _require(asset: Asset | None, asset_id: int) -> Asset:
    if asset is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=f"asset {asset_id} not found"
        )
    return asset


@app.get("/health", response_model=HealthResponse, tags=["ops"])
def health(connection: Connection) -> HealthResponse:
    return HealthResponse(
        status="ok", version=settings.api_version, assets=count_assets(connection)
    )


@app.post(
    "/assets",
    response_model=Asset,
    status_code=status.HTTP_201_CREATED,
    responses={409: {"description": "Tag already exists"}},
    tags=["assets"],
)
def create(connection: Connection, payload: AssetCreate, response: Response) -> Asset:
    try:
        asset = create_asset(connection, payload)
    except DuplicateTagError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from None
    response.headers["Location"] = f"/assets/{asset.id}"
    return asset


@app.get("/assets", response_model=AssetPage, tags=["assets"])
def list_page(
    connection: Connection,
    limit: int = Query(
        default=settings.default_page_size, ge=1, le=settings.max_page_size
    ),
    offset: int = Query(default=0, ge=0),
    asset_class: AssetClass | None = Query(default=None),
    owner: str | None = Query(default=None, max_length=120),
    min_criticality: int | None = Query(default=None, ge=1, le=4),
) -> AssetPage:
    items, total = list_assets(
        connection,
        limit=limit,
        offset=offset,
        asset_class=asset_class,
        owner=owner,
        min_criticality=min_criticality,
    )
    return AssetPage(items=items, total=total, limit=limit, offset=offset)


@app.get("/assets/{asset_id}", response_model=Asset, tags=["assets"])
def read(connection: Connection, asset_id: int) -> Asset:
    return _require(get_asset(connection, asset_id), asset_id)


@app.patch("/assets/{asset_id}", response_model=Asset, tags=["assets"])
def patch(connection: Connection, asset_id: int, payload: AssetUpdate) -> Asset:
    updated = update_asset(connection, asset_id, payload)
    return _require(updated, asset_id)


@app.delete(
    "/assets/{asset_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    responses={404: {"description": "Asset not found"}},
    tags=["assets"],
)
def remove(connection: Connection, asset_id: int) -> Response:
    if not delete_asset(connection, asset_id):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail=f"asset {asset_id} not found"
        )
    return Response(status_code=status.HTTP_204_NO_CONTENT)
