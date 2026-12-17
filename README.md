# asset-inventory-api

Small, tested REST service for asset inventory. FastAPI + SQLite, no ORM, no magic,
22 tests covering the happy path *and* the failure modes that matter.

Built as a reference for the things that go wrong in real services: unvalidated
writes, string-interpolated SQL, over-permissive CORS, containers running as root.

```
$ pytest -q
22 passed
```

## Endpoints

| Method | Path | Behaviour |
| --- | --- | --- |
| `GET` | `/health` | Liveness plus asset count |
| `POST` | `/assets` | Create; `201` + `Location`, `409` on duplicate tag |
| `GET` | `/assets` | Paginated list; filters: `asset_class`, `owner`, `min_criticality` |
| `GET` | `/assets/{id}` | Single asset, `404` when absent |
| `PATCH` | `/assets/{id}` | Partial update; only supplied fields change |
| `DELETE` | `/assets/{id}` | `204` on success, `404` when absent |

Interactive docs at `/docs` (OpenAPI is generated from the Pydantic models).

## Quick start

```bash
python -m venv .venv && .venv/Scripts/activate     # Windows; use source .venv/bin/activate elsewhere
pip install -r requirements-dev.txt

uvicorn app.main:app --reload     # development
pytest -q                         # 22 tests
ruff check .                      # lint
```

```bash
curl -s localhost:8000/assets -H 'content-type: application/json' -d '{
  "tag": "SRV-DC01", "hostname": "srv-dc01.corp.local",
  "asset_class": "server", "owner": "platform", "criticality": 4,
  "ip_address": "10.20.4.10"
}'
```

```
{"id":1,"tag":"SRV-DC01","hostname":"srv-dc01.corp.local","asset_class":"server",
 "owner":"platform","criticality":4,"ip_address":"10.20.4.10",
 "created_at":"2026-12-17T09:12:44+00:00","updated_at":"2026-12-17T09:12:44+00:00"}
```

## Docker

```bash
docker build -t asset-inventory-api .
docker run --rm -p 8000:8000 -v inventory:/data asset-inventory-api
```

The image runs as UID 10001, has a healthcheck, and takes no build arguments —
nothing secret is baked in. Configuration is entirely environment-driven:

| Variable | Default | Purpose |
| --- | --- | --- |
| `INVENTORY_DB` | `inventory.db` | SQLite file path |
| `INVENTORY_TITLE` | `Asset Inventory API` | OpenAPI title |
| `INVENTORY_PAGE_SIZE` | `50` | Default page size |
| `INVENTORY_MAX_PAGE_SIZE` | `200` | Hard cap on `limit` |

Page-size variables are read at import time because they become FastAPI validator
defaults; everything else is read per request.

## Design decisions

**Validation is strict and rejects unknown fields.** Pydantic runs with
`extra="forbid"`, so `{"tag": "X", "is_admin": true}` is a `422`, not a silently
accepted write. Tags are constrained to `^[A-Za-z0-9][A-Za-z0-9._-]*$`, which also
means obvious injection payloads never reach the database layer.

**SQL is parameterised everywhere.** `store.py` builds `WHERE` clauses from a fixed
set of column names and passes every value as a bound parameter. Column names come
from `model_dump()`, never from request bodies. There is no place where user input is
concatenated into a statement.

**Uniqueness is enforced by the database, not by a read-then-write check.** The
`UNIQUE COLLATE NOCASE` constraint means two concurrent creates cannot both win, and
a race shows up as a clean `409` rather than duplicate rows.

**Timestamps are UTC with second precision.** Stored as ISO 8601 strings so the file
is greppable and portable; `created_at` never changes, `updated_at` is set on write.

**No CORS middleware.** Same-origin only by default. Adding a wildcard is a one-line
change that should require a deliberate decision, not a copy-paste default.

**Security headers are applied to every response** — `nosniff`, `DENY` framing,
`no-referrer`, `no-store`.

## Testing approach

| Area | Cases |
| --- | --- |
| Create | success, duplicate tag, case-insensitive duplicate, `Location` header |
| Validation | short tag, bad pattern, invalid IP, bad class, criticality bounds, unknown field |
| Read | found, `404`, `404` body shape |
| List | pagination, `total`, `limit` cap, class and criticality filters |
| Update | partial update preserves other fields, unknown field rejected, `404` |
| Delete | `204` then `404`, repeat delete `404` |
| Hardening | security headers present, no CORS header, injection attempt rejected |

## Known limitations

- **No authentication or authorisation.** This is an inventory *service skeleton*,
  not a deployable internet-facing API. Adding OIDC/JWT verification and per-route
  scopes is the first thing to do before exposing it.
- **No rate limiting.** Put it behind a gateway or add `slowapi`.
- **SQLite concurrency ceiling.** Fine for a small estate and for tests; swap the
  store for PostgreSQL under real write load.
- **Soft deletes are not implemented.** `DELETE` is permanent; an audit trail would
  need a `deleted_at` column and a partial index.
- **No migration tooling.** The schema is created idempotently with
  `CREATE TABLE IF NOT EXISTS`; real schema evolution needs versioned migrations.

## Roadmap

- [ ] OIDC bearer-token auth with scopes (`assets:read`, `assets:write`)
- [ ] Audit log of every mutation with actor identity
- [ ] Alembic-style versioned migrations
- [ ] Optimistic concurrency via `If-Unmodified-Since` / ETags
- [ ] Bulk import from CSV with per-row error reporting

## License

MIT — see [LICENSE](LICENSE).
