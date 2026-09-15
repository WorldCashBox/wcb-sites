from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.integrations.office_registry import OfficeRegistrySite
from app.models import SiteRef
from app.repositories import AuditRepository


class RegistryReconcileError(Exception):
    def __init__(self, status_code: int, code: str, message: str) -> None:
        super().__init__(code)
        self.status_code = status_code
        self.code = code
        self.message = message


@dataclass(frozen=True, slots=True)
class RegistryReconcileResult:
    remote_count: int
    created: int
    adopted: int
    updated: int
    unchanged: int
    unmanaged: int


def _semantic_state(site: SiteRef) -> tuple[str, dict, bool]:
    return site.name, dict(site.origins or {}), bool(site.active)


def _remote_state(site: OfficeRegistrySite) -> tuple[str, dict, bool]:
    return site.name, dict(site.origins), site.active


class RegistryReconciler:
    def __init__(self, db: Session) -> None:
        self.db = db
        self.audit = AuditRepository(db)

    def reconcile(
        self,
        *,
        org_id: str,
        actor_sub: str,
        request_id: str,
        remote_sites: list[OfficeRegistrySite],
    ) -> RegistryReconcileResult:
        try:
            result = self._apply(
                org_id=org_id,
                actor_sub=actor_sub,
                request_id=request_id,
                remote_sites=remote_sites,
            )
            self.db.commit()
            return result
        except RegistryReconcileError:
            self.db.rollback()
            raise
        except IntegrityError as exc:
            self.db.rollback()
            raise RegistryReconcileError(
                409,
                "registry_mapping_conflict",
                "Registry identity conflicts with an existing site",
            ) from exc
        except Exception:
            self.db.rollback()
            raise

    def _apply(
        self,
        *,
        org_id: str,
        actor_sub: str,
        request_id: str,
        remote_sites: list[OfficeRegistrySite],
    ) -> RegistryReconcileResult:
        remote_by_key: dict[str, OfficeRegistrySite] = {}
        remote_by_id: dict[uuid.UUID, OfficeRegistrySite] = {}
        for remote in remote_sites:
            if remote.org_id != org_id:
                raise RegistryReconcileError(
                    502,
                    "office_registry_tenant_mismatch",
                    "Office registry returned another tenant",
                )
            if remote.site_key in remote_by_key or remote.id in remote_by_id:
                raise RegistryReconcileError(
                    502,
                    "office_registry_duplicate_identity",
                    "Office registry returned duplicate site identity",
                )
            remote_by_key[remote.site_key] = remote
            remote_by_id[remote.id] = remote

        local_sites = list(
            self.db.scalars(
                select(SiteRef)
                .where(SiteRef.org_id == org_id)
                .order_by(SiteRef.site_key.asc())
                .with_for_update()
            ).all()
        )
        local_by_key = {site.site_key: site for site in local_sites}
        local_by_registry_id = {
            site.registry_id: site
            for site in local_sites
            if site.registry_id is not None
        }

        missing_managed = [
            site.site_key
            for site in local_sites
            if site.registry_id is not None and site.registry_id not in remote_by_id
        ]
        if missing_managed:
            raise RegistryReconcileError(
                409,
                "registry_snapshot_incomplete",
                "Office snapshot is missing an already managed site",
            )

        now = datetime.now(UTC)
        created = adopted = updated = unchanged = 0

        for remote in sorted(remote_sites, key=lambda item: item.site_key):
            by_key = local_by_key.get(remote.site_key)
            by_id = local_by_registry_id.get(remote.id)
            if by_key is not None and by_id is not None and by_key.id != by_id.id:
                raise RegistryReconcileError(
                    409,
                    "registry_mapping_conflict",
                    "Registry id and site key map to different local sites",
                )
            local = by_id or by_key
            if local is None:
                local = SiteRef(
                    org_id=org_id,
                    site_key=remote.site_key,
                    name=remote.name,
                    origins=dict(remote.origins),
                    active=remote.active,
                    registry_id=remote.id,
                    registry_version=remote.registry_version,
                    registry_synced_at=now,
                )
                self.db.add(local)
                self.db.flush()
                local_by_key[local.site_key] = local
                local_by_registry_id[remote.id] = local
                created += 1
                self._audit(
                    site=local,
                    actor_sub=actor_sub,
                    request_id=request_id,
                    action="registry.site_created",
                )
                continue

            if local.site_key != remote.site_key:
                raise RegistryReconcileError(
                    409,
                    "registry_mapping_conflict",
                    "Registry id is already bound to another site key",
                )
            if local.registry_id is not None and local.registry_id != remote.id:
                raise RegistryReconcileError(
                    409,
                    "registry_mapping_conflict",
                    "Site key is already bound to another registry id",
                )

            if local.registry_id is None:
                local.registry_id = remote.id
                local.registry_version = remote.registry_version
                local.name = remote.name
                local.origins = dict(remote.origins)
                local.active = remote.active
                local.registry_synced_at = now
                local_by_registry_id[remote.id] = local
                adopted += 1
                self._audit(
                    site=local,
                    actor_sub=actor_sub,
                    request_id=request_id,
                    action="registry.site_adopted",
                )
                continue

            if local.registry_version is None:
                raise RegistryReconcileError(
                    409,
                    "registry_mapping_invalid",
                    "Local registry binding is incomplete",
                )
            if remote.registry_version < local.registry_version:
                raise RegistryReconcileError(
                    409,
                    "registry_version_stale",
                    "Office registry version is older than the local projection",
                )
            if remote.registry_version == local.registry_version:
                if _semantic_state(local) != _remote_state(remote):
                    raise RegistryReconcileError(
                        409,
                        "registry_version_drift",
                        "Registry data changed without a version increment",
                    )
                local.registry_synced_at = now
                unchanged += 1
                continue

            local.name = remote.name
            local.origins = dict(remote.origins)
            local.active = remote.active
            local.registry_version = remote.registry_version
            local.registry_synced_at = now
            updated += 1
            self._audit(
                site=local,
                actor_sub=actor_sub,
                request_id=request_id,
                action="registry.site_updated",
            )

        unmanaged = sum(site.registry_id is None for site in local_sites)
        return RegistryReconcileResult(
            remote_count=len(remote_sites),
            created=created,
            adopted=adopted,
            updated=updated,
            unchanged=unchanged,
            unmanaged=unmanaged,
        )

    def _audit(
        self,
        *,
        site: SiteRef,
        actor_sub: str,
        request_id: str,
        action: str,
    ) -> None:
        self.audit.create(
            org_id=site.org_id,
            site_id=site.id,
            actor_sub=actor_sub,
            action=action,
            entity_type="site_ref",
            entity_id=str(site.id),
            result="success",
            request_id=request_id,
            metadata={
                "site_key": site.site_key,
                "registry_id": str(site.registry_id),
                "registry_version": site.registry_version,
            },
        )
