"""API tests. Every case asserts observable behaviour, including the negative ones."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.main import app

VALID = {
    "tag": "SRV-DC01",
    "hostname": "srv-dc01.corp.local",
    "asset_class": "server",
    "owner": "platform",
    "criticality": 4,
    "ip_address": "10.20.4.10",
}


@pytest.fixture()
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    monkeypatch.setenv("INVENTORY_DB", str(tmp_path / "test.db"))
    with TestClient(app) as test_client:
        yield test_client


def create(client: TestClient, **overrides) -> dict:
    payload = {**VALID, **overrides}
    response = client.post("/assets", json=payload)
    assert response.status_code == 201, response.text
    return response.json()


# ----------------------------------------------------------------- health


def test_health_reports_empty_inventory(client: TestClient):
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "version": "1.0.0", "assets": 0}


# ----------------------------------------------------------------- create


def test_create_returns_asset_and_location(client: TestClient):
    response = client.post("/assets", json=VALID)
    assert response.status_code == 201
    body = response.json()
    assert body["id"] > 0
    assert body["tag"] == "SRV-DC01"
    assert body["ip_address"] == "10.20.4.10"
    assert response.headers["location"] == f"/assets/{body['id']}"
    assert body["created_at"] == body["updated_at"]


def test_duplicate_tag_is_conflict(client: TestClient):
    create(client)
    response = client.post("/assets", json=VALID)
    assert response.status_code == 409
    assert "already exists" in response.json()["detail"]


def test_duplicate_tag_is_case_insensitive(client: TestClient):
    create(client)
    response = client.post("/assets", json={**VALID, "tag": "srv-dc01"})
    assert response.status_code == 409


@pytest.mark.parametrize(
    "field,value",
    [
        ("tag", "ab"),  # too short
        ("tag", "-leading-dash"),  # pattern violation
        ("criticality", 5),
        ("criticality", 0),
        ("ip_address", "999.1.1.1"),
        ("hostname", ""),
        ("asset_class", "toaster"),
    ],
)
def test_invalid_values_are_rejected(client: TestClient, field: str, value: object):
    response = client.post("/assets", json={**VALID, field: value})
    assert response.status_code == 422
    assert field in response.text


def test_unknown_fields_are_rejected(client: TestClient):
    response = client.post("/assets", json={**VALID, "is_admin": True})
    assert response.status_code == 422


def test_injection_attempt_in_tag_is_rejected(client: TestClient):
    """The pattern rejects it; the parameterised layer is the second line of defence."""
    response = client.post(
        "/assets", json={**VALID, "tag": "SRV-1'; DROP TABLE assets;--"}
    )
    assert response.status_code == 422
    # The table must still be there and usable.
    assert client.get("/health").json()["assets"] == 0
    create(client)


# ----------------------------------------------------------------- read


def test_get_asset_and_404(client: TestClient):
    created = create(client)
    assert client.get(f"/assets/{created['id']}").status_code == 200
    response = client.get("/assets/9999")
    assert response.status_code == 404
    assert response.json()["detail"] == "asset 9999 not found"


# ----------------------------------------------------------------- list


def test_pagination_and_total(client: TestClient):
    for index in range(3):
        create(client, tag=f"SRV-00{index}", hostname=f"srv{index}.corp.local")
    page = client.get("/assets", params={"limit": 2, "offset": 0}).json()
    assert page["total"] == 3
    assert len(page["items"]) == 2
    assert page["limit"] == 2

    second = client.get("/assets", params={"limit": 2, "offset": 2}).json()
    assert len(second["items"]) == 1


def test_limit_upper_bound_is_enforced(client: TestClient):
    response = client.get("/assets", params={"limit": 5000})
    assert response.status_code == 422


def test_filter_by_class_and_criticality(client: TestClient):
    create(client, tag="SRV-A", asset_class="server", criticality=4)
    create(client, tag="WKS-A", asset_class="workstation", criticality=1)

    servers = client.get("/assets", params={"asset_class": "server"}).json()
    assert [item["tag"] for item in servers["items"]] == ["SRV-A"]

    important = client.get("/assets", params={"min_criticality": 3}).json()
    assert [item["tag"] for item in important["items"]] == ["SRV-A"]


# ----------------------------------------------------------------- update


def test_patch_updates_only_supplied_fields(client: TestClient):
    created = create(client)
    response = client.patch(f"/assets/{created['id']}", json={"owner": "soc"})
    assert response.status_code == 200
    body = response.json()
    assert body["owner"] == "soc"
    assert body["hostname"] == created["hostname"]
    assert body["criticality"] == created["criticality"]


def test_patch_unknown_field_is_rejected(client: TestClient):
    created = create(client)
    response = client.patch(f"/assets/{created['id']}", json={"is_admin": True})
    assert response.status_code == 422


def test_patch_missing_asset_is_404(client: TestClient):
    assert client.patch("/assets/424242", json={"owner": "x"}).status_code == 404


# ----------------------------------------------------------------- delete


def test_delete_then_404(client: TestClient):
    created = create(client)
    assert client.delete(f"/assets/{created['id']}").status_code == 204
    assert client.get(f"/assets/{created['id']}").status_code == 404
    assert client.delete(f"/assets/{created['id']}").status_code == 404


# ----------------------------------------------------------------- headers


def test_security_headers_present(client: TestClient):
    headers = client.get("/health").headers
    assert headers["x-content-type-options"] == "nosniff"
    assert headers["x-frame-options"] == "DENY"
    assert headers["referrer-policy"] == "no-referrer"
    assert headers["cache-control"] == "no-store"
    assert "access-control-allow-origin" not in headers
