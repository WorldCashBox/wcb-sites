from __future__ import annotations

import uuid

import pytest
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from app.deps import office_registry_client
from app.integrations.office_registry import OfficeRegistrySite
from app.models import AuditEvent, SiteRef
from tests.conftest import auth_cookie, auth_header, make_token


REGISTRY_ID = uuid.UUID("50af0dae-8e3a-482f-936e-d99db430de8e")


def remote_site(**overrides) -> OfficeRegistrySite:
    payload = {
        "id": REGISTRY_ID,
        "org_id": "wcb",
        "site_key": "worldcashbox",
        "name": "worldcashbox.ru",
        "origins": {
            "production": "https://worldcashbox.ru",
            "preview": "https://worldcashbox.ru",
        },
        "active": True,
        "registry_version": 1,
    }
    payload.update(overrides)
    return OfficeRegistrySite.model_validate(payload)


class FakeRegistryClient:
    def __init__(self, sites: list[OfficeRegistrySite]) -> None:
        self.sites = sites
        self.calls: list[dict[str, str]] = []

    def fetch_sites(self, *, access_token: str, org_id: str, request_id: str):
        self.calls.append(
            {"access_token": access_token, "org_id": org_id, "request_id": request_id}
        )
        return list(self.sites)


def install_fake(client, fake: FakeRegistryClient) -> None:
    client.app.dependency_overrides[office_registry_client] = lambda: fake


def test_admin_adopts_seed_and_reconcile_is_idempotent(client, db_session):
    token = make_token(role="admin")
    fake = FakeRegistryClient([remote_site()])
    install_fake(client, fake)

    response = client.post(
        "/api/v1/registry/reconcile",
        headers={**auth_header(token), "X-Request-Id": "registry-adopt"},
    )
    assert response.status_code == 200, response.text
    assert response.json() == {
        "remote_count": 1,
        "created": 0,
        "adopted": 1,
        "updated": 0,
        "unchanged": 0,
        "unmanaged": 0,
    }
    assert fake.calls == [
        {
            "access_token": token,
            "org_id": "wcb",
            "request_id": "registry-adopt",
        }
    ]

    db_session.expire_all()
    site = db_session.scalar(
        select(SiteRef).where(SiteRef.site_key == "worldcashbox")
    )
    assert site is not None
    assert site.registry_id == REGISTRY_ID
    assert site.registry_version == 1
    assert site.registry_synced_at is not None
    assert db_session.scalar(
        select(func.count()).select_from(AuditEvent).where(
            AuditEvent.action == "registry.site_adopted"
        )
    ) == 1

    response = client.post(
        "/api/v1/registry/reconcile", headers=auth_header(token)
    )
    assert response.status_code == 200, response.text
    assert response.json()["unchanged"] == 1


def test_cookie_token_is_forwarded_to_office(client):
    token = make_token(role="admin")
    fake = FakeRegistryClient([remote_site()])
    install_fake(client, fake)

    response = client.post(
        "/api/v1/registry/reconcile",
        cookies=auth_cookie(token),
        headers={"X-Request-Id": "registry-cookie"},
    )

    assert response.status_code == 200, response.text
    assert fake.calls == [
        {
            "access_token": token,
            "org_id": "wcb",
            "request_id": "registry-cookie",
        }
    ]


def test_new_registry_site_is_created_without_content_and_local_site_is_reported(
    client, db_session
):
    new_registry_id = uuid.uuid4()
    fake = FakeRegistryClient(
        [
            remote_site(
                id=new_registry_id,
                site_key="evobox",
                name="Evobox",
                origins={"production": "https://evobox.ru"},
            )
        ]
    )
    install_fake(client, fake)

    response = client.post(
        "/api/v1/registry/reconcile",
        headers=auth_header(make_token(role="admin")),
    )

    assert response.status_code == 200, response.text
    assert response.json() == {
        "remote_count": 1,
        "created": 1,
        "adopted": 0,
        "updated": 0,
        "unchanged": 0,
        "unmanaged": 1,
    }
    db_session.expire_all()
    created = db_session.scalar(
        select(SiteRef).where(SiteRef.registry_id == new_registry_id)
    )
    assert created is not None
    assert created.site_key == "evobox"
    assert created.content_types == []


def test_newer_snapshot_updates_and_stale_or_drift_rolls_back(client, db_session):
    token = make_token(role="admin")
    fake = FakeRegistryClient([remote_site()])
    install_fake(client, fake)
    assert client.post(
        "/api/v1/registry/reconcile", headers=auth_header(token)
    ).status_code == 200

    fake.sites = [remote_site(name="New name", registry_version=2, active=False)]
    response = client.post(
        "/api/v1/registry/reconcile", headers=auth_header(token)
    )
    assert response.status_code == 200, response.text
    assert response.json()["updated"] == 1

    db_session.expire_all()
    site = db_session.scalar(
        select(SiteRef).where(SiteRef.site_key == "worldcashbox")
    )
    assert site is not None
    assert site.name == "New name"
    assert site.active is False
    assert site.registry_version == 2

    fake.sites = [remote_site(name="Old", registry_version=1)]
    response = client.post(
        "/api/v1/registry/reconcile", headers=auth_header(token)
    )
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "registry_version_stale"

    fake.sites = [remote_site(name="Drift", registry_version=2, active=False)]
    response = client.post(
        "/api/v1/registry/reconcile", headers=auth_header(token)
    )
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "registry_version_drift"

    db_session.expire_all()
    site = db_session.scalar(
        select(SiteRef).where(SiteRef.site_key == "worldcashbox")
    )
    assert site is not None
    assert (site.name, site.registry_version, site.active) == ("New name", 2, False)


def test_multirow_failure_rolls_back_earlier_created_site(client, db_session):
    token = make_token(role="admin")
    fake = FakeRegistryClient([remote_site(registry_version=2)])
    install_fake(client, fake)
    assert client.post(
        "/api/v1/registry/reconcile", headers=auth_header(token)
    ).status_code == 200

    transient_id = uuid.uuid4()
    fake.sites = [
        remote_site(
            id=transient_id,
            site_key="aaa-new",
            name="Must roll back",
            origins={"production": "https://new.example"},
        ),
        remote_site(registry_version=1),
    ]
    response = client.post(
        "/api/v1/registry/reconcile", headers=auth_header(token)
    )

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "registry_version_stale"
    db_session.expire_all()
    assert db_session.scalar(
        select(SiteRef).where(SiteRef.registry_id == transient_id)
    ) is None
    managed = db_session.scalar(
        select(SiteRef).where(SiteRef.registry_id == REGISTRY_ID)
    )
    assert managed is not None and managed.registry_version == 2


def test_manager_cannot_reconcile_and_fake_is_not_called(client):
    fake = FakeRegistryClient([remote_site()])
    install_fake(client, fake)
    response = client.post(
        "/api/v1/registry/reconcile",
        headers=auth_header(make_token(role="manager")),
    )
    assert response.status_code == 403
    assert fake.calls == []


def test_snapshot_tenant_mismatch_is_atomic(client, db_session):
    fake = FakeRegistryClient(
        [remote_site(org_id="other", site_key="foreign", id=uuid.uuid4())]
    )
    install_fake(client, fake)
    response = client.post(
        "/api/v1/registry/reconcile",
        headers=auth_header(make_token(role="admin")),
    )
    assert response.status_code == 502
    assert response.json()["error"]["code"] == "office_registry_tenant_mismatch"
    db_session.expire_all()
    assert db_session.scalar(select(func.count()).select_from(SiteRef)) == 1


def test_missing_managed_site_fails_without_deactivation(client, db_session):
    token = make_token(role="admin")
    fake = FakeRegistryClient([remote_site()])
    install_fake(client, fake)
    assert client.post(
        "/api/v1/registry/reconcile", headers=auth_header(token)
    ).status_code == 200

    fake.sites = []
    response = client.post(
        "/api/v1/registry/reconcile", headers=auth_header(token)
    )
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "registry_snapshot_incomplete"
    db_session.expire_all()
    site = db_session.scalar(select(SiteRef).where(SiteRef.registry_id == REGISTRY_ID))
    assert site is not None and site.active is True


def test_registry_id_cannot_move_to_another_site_key(client, db_session):
    token = make_token(role="admin")
    fake = FakeRegistryClient([remote_site()])
    install_fake(client, fake)
    assert client.post(
        "/api/v1/registry/reconcile", headers=auth_header(token)
    ).status_code == 200

    fake.sites = [remote_site(site_key="renamed")]
    response = client.post(
        "/api/v1/registry/reconcile", headers=auth_header(token)
    )

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "registry_mapping_conflict"
    db_session.expire_all()
    site = db_session.scalar(select(SiteRef).where(SiteRef.registry_id == REGISTRY_ID))
    assert site is not None and site.site_key == "worldcashbox"


@pytest.mark.parametrize(
    ("registry_id", "registry_version"),
    [
        (None, 1),
        (uuid.uuid4(), None),
        (uuid.uuid4(), 0),
    ],
)
def test_database_rejects_incomplete_registry_binding(
    db_session, registry_id, registry_version
):
    db_session.add(
        SiteRef(
            org_id="wcb",
            site_key=f"invalid-{uuid.uuid4().hex[:8]}",
            name="Invalid",
            origins={"production": "https://invalid.example"},
            active=True,
            registry_id=registry_id,
            registry_version=registry_version,
            registry_synced_at=None,
        )
    )
    with pytest.raises(IntegrityError):
        db_session.flush()
    db_session.rollback()
