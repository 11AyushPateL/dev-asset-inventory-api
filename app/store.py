"""SQLite persistence layer.

Every statement is parameterised. There is no string interpolation of user input
into SQL anywhere in this module, which makes injection impossible by construction
rather than by escaping.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Iterable
from datetime import datetime, timezone
from pathlib import Path

from .models import Asset, AssetCreate, AssetUpdate

SCHEMA = """
CREATE TABLE IF NOT EXISTS assets (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    tag         TEXT    NOT NULL UNIQUE COLLATE NOCASE,
    hostname    TEXT    NOT NULL,
    asset_class TEXT    NOT NULL,
    owner       TEXT    NOT NULL DEFAULT '',
    criticality INTEGER NOT NULL CHECK (criticality BETWEEN 1 AND 4),
    ip_address  TEXT,
    created_at  TEXT    NOT NULL,
    updated_at  TEXT    NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_assets_class ON assets (asset_class);
CREATE INDEX IF NOT EXISTS idx_assets_owner ON assets (owner);
"""

_ASSET_COLUMNS = (
    "id",
    "tag",
    "hostname",
    "asset_class",
    "owner",
    "criticality",
    "ip_address",
    "created_at",
    "updated_at",
)


class DuplicateTagError(Exception):
    """Raised when a tag already exists. Mapped to HTTP 409 by the API layer."""


def connect(db_path: str | Path) -> sqlite3.Connection:
    """Open a connection with row access by name and foreign keys enforced."""
    path = Path(db_path)
    if path.parent and str(path.parent) not in {"", "."}:
        path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(path, check_same_thread=False)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    connection.execute("PRAGMA journal_mode = WAL")
    return connection


def init_db(connection: sqlite3.Connection) -> None:
    connection.executescript(SCHEMA)
    connection.commit()


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _row_to_asset(row: sqlite3.Row) -> Asset:
    return Asset(**{column: row[column] for column in _ASSET_COLUMNS})


def create_asset(connection: sqlite3.Connection, payload: AssetCreate) -> Asset:
    now = _now()
    ip = str(payload.ip_address) if payload.ip_address is not None else None
    try:
        cursor = connection.execute(
            """
            INSERT INTO assets
                (tag, hostname, asset_class, owner, criticality, ip_address, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                payload.tag,
                payload.hostname,
                payload.asset_class,
                payload.owner,
                payload.criticality,
                ip,
                now,
                now,
            ),
        )
    except sqlite3.IntegrityError as exc:
        if "UNIQUE" in str(exc).upper():
            raise DuplicateTagError(f"asset tag {payload.tag!r} already exists") from None
        raise
    connection.commit()
    created = get_asset(connection, int(cursor.lastrowid))
    assert created is not None  # just inserted in the same connection
    return created


def get_asset(connection: sqlite3.Connection, asset_id: int) -> Asset | None:
    row = connection.execute(
        f"SELECT {', '.join(_ASSET_COLUMNS)} FROM assets WHERE id = ?", (asset_id,)
    ).fetchone()
    return _row_to_asset(row) if row else None


def list_assets(
    connection: sqlite3.Connection,
    *,
    limit: int,
    offset: int,
    asset_class: str | None = None,
    owner: str | None = None,
    min_criticality: int | None = None,
) -> tuple[list[Asset], int]:
    where: list[str] = []
    params: list[object] = []

    if asset_class:
        where.append("asset_class = ?")
        params.append(asset_class)
    if owner:
        where.append("owner = ?")
        params.append(owner)
    if min_criticality is not None:
        where.append("criticality >= ?")
        params.append(min_criticality)

    clause = f" WHERE {' AND '.join(where)}" if where else ""
    total = connection.execute(
        f"SELECT COUNT(*) AS n FROM assets{clause}", tuple(params)
    ).fetchone()["n"]

    rows = connection.execute(
        f"SELECT {', '.join(_ASSET_COLUMNS)} FROM assets{clause} "
        "ORDER BY id LIMIT ? OFFSET ?",
        (*params, limit, offset),
    ).fetchall()
    return [_row_to_asset(row) for row in rows], int(total)


def update_asset(
    connection: sqlite3.Connection, asset_id: int, patch: AssetUpdate
) -> Asset | None:
    fields = patch.model_dump(exclude_unset=True)
    if not fields:
        return get_asset(connection, asset_id)

    assignments: list[str] = []
    params: list[object] = []
    for column, value in fields.items():
        assignments.append(f"{column} = ?")
        if column == "ip_address" and value is not None:
            value = str(value)
        params.append(value)

    assignments.append("updated_at = ?")
    params.append(_now())
    params.append(asset_id)

    cursor = connection.execute(
        f"UPDATE assets SET {', '.join(assignments)} WHERE id = ?", tuple(params)
    )
    connection.commit()
    if cursor.rowcount == 0:
        return None
    return get_asset(connection, asset_id)


def delete_asset(connection: sqlite3.Connection, asset_id: int) -> bool:
    cursor = connection.execute("DELETE FROM assets WHERE id = ?", (asset_id,))
    connection.commit()
    return cursor.rowcount > 0


def count_assets(connection: sqlite3.Connection) -> int:
    return int(connection.execute("SELECT COUNT(*) AS n FROM assets").fetchone()["n"])


def seed(connection: sqlite3.Connection, payloads: Iterable[AssetCreate]) -> int:
    """Insert demo data. Existing tags are skipped, so this is idempotent."""
    inserted = 0
    for payload in payloads:
        try:
            create_asset(connection, payload)
            inserted += 1
        except DuplicateTagError:
            continue
    return inserted
