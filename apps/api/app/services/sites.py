from __future__ import annotations

import copy
import uuid
import re
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from typing import Any

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.services.catalog_control import SHARED, excluded_products, merge_import, shared_payload
from app.checksum import canonical_json_bytes, payload_checksum
from app.config import Settings, get_settings
from app.models import (
    DeliveryAttempt,
    Entry,
    MediaAsset,
    MediaVariant,
    MediaVersion,
    ObservedDeployment,
    OutboxEvent,
    OUTBOX_TOPIC_RELEASE_DELIVER,
    PreviewSnapshot,
    RELEASE_ENVIRONMENT_PRODUCTION,
    RELEASE_STREAM_BLOG,
    RELEASE_STREAM_CATALOG,
    RELEASE_STREAM_CONTENT,
    Release,
    ReleaseItem,
    Revision,
    SiteRef,
    release_delivery_key,
)
from app.repositories import (
    AuditRepository,
    ContentTypeRepository,
    EntryRepository,
    ObservedDeploymentRepository,
    OutboxRepository,
    ReleaseItemRepository,
    ReleaseRepository,
    RevisionRepository,
    SiteRepository,
)
from app.security import MACHINE_ARTICLE_SUB, validate_payload
from app.services.product_normalize import normalize_product_payload_for_schema
from app.services.release_worker import count_outbox_generations


SITE_SETTINGS_SLUG = "site-settings"
SITE_SETTINGS_CONTENT_TYPE = "site_settings"
SITE_SETTINGS_ENTRY_KEY = "site:global"
SITE_SETTINGS_SCHEMA_VERSION = 1
PAGE_HOME_SLUG = "home"
PAGE_HOME_CONTENT_TYPE = "page.home"
PAGE_HOME_ENTRY_KEY = "route:/"
PAGE_HOME_SCHEMA_VERSION = 1
PAGE_HOME_V2_SCHEMA_VERSION = 2
PROMOTION_CONTENT_TYPE = "promotion"
PROMOTION_SCHEMA_VERSION = 1
CATALOG_TAXONOMY_CONTENT_TYPE = "catalog.taxonomy"
CATALOG_TAXONOMY_ENTRY_KEY = "catalog:taxonomy"
CATALOG_TAXONOMY_SCHEMA_VERSION = 1
PRODUCT_CONTENT_TYPE = "product"
PRODUCT_SCHEMA_VERSION = 1
ARTICLE_CONTENT_TYPE = "article"
ARTICLE_SCHEMA_VERSION = 1
RENDERER_CONTRACT_V1 = "worldcashbox@1"
RENDERER_CONTRACT_V2 = "worldcashbox@2"
RENDERER_CONTRACT_CATALOG = "worldcashbox-catalog@1"
RENDERER_CONTRACT_BLOG = "worldcashbox-blog@1"
PRODUCT_ID_RE = re.compile(r"^[A-Za-z0-9._:-]+$")
ARTICLE_SLUG_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
SBIS_OWNED_FIELDS = ("sbisId", "sbisPriceListId", "sbisWarehouseId")


def sbis_owned_changes(previous: dict[str, Any], proposed: dict[str, Any]) -> list[str]:
    if not previous.get("sbisId"):
        return []
    return [field for field in SBIS_OWNED_FIELDS if previous.get(field) != proposed.get(field)]


class ServiceError(Exception):
    def __init__(
        self,
        status_code: int,
        code: str,
        message: str,
        *,
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(code)
        self.status_code = status_code
        self.code = code
        self.message = message
        self.details = details or {}


class SitesService:
    def __init__(self, db: Session, settings: Settings | None = None) -> None:
        self.db = db
        self.settings = settings or get_settings()
        self.sites = SiteRepository(db)
        self.content_types = ContentTypeRepository(db)
        self.entries = EntryRepository(db)
        self.revisions = RevisionRepository(db)
        self.audit = AuditRepository(db)
        self.releases = ReleaseRepository(db)
        self.release_items = ReleaseItemRepository(db)
        self.outbox = OutboxRepository(db)
        self.observed = ObservedDeploymentRepository(db)

    def list_sites(self, org_id: str):
        return self.sites.list_sites(org_id)

    def list_content_types(self, org_id: str, site_key: str):
        site = self._require_site(org_id, site_key)
        return self.content_types.list_for_site(org_id, site.id)

    def get_site_settings_entry(self, org_id: str, site_key: str):
        site, content_type, entry = self._resolve_entry(
            org_id, site_key, SITE_SETTINGS_CONTENT_TYPE, SITE_SETTINGS_SCHEMA_VERSION,
            SITE_SETTINGS_ENTRY_KEY, "site_settings"
        )
        head = self.revisions.get_head(org_id, entry.id)
        return site, content_type, entry, head

    def get_page_home_entry(self, org_id: str, site_key: str):
        site, content_type, entry = self._resolve_entry(
            org_id, site_key, PAGE_HOME_CONTENT_TYPE, PAGE_HOME_SCHEMA_VERSION,
            PAGE_HOME_ENTRY_KEY, "page.home"
        )
        return site, content_type, entry, self.revisions.get_head(org_id, entry.id)

    def get_page_home_v2_entry(self, org_id: str, site_key: str):
        site, content_type, entry = self._resolve_entry(
            org_id, site_key, PAGE_HOME_CONTENT_TYPE, PAGE_HOME_V2_SCHEMA_VERSION,
            PAGE_HOME_ENTRY_KEY, "page.home",
        )
        return site, content_type, entry, self.revisions.get_head(org_id, entry.id)

    def create_site_settings_revision(
        self,
        *,
        org_id: str,
        site_key: str,
        actor_sub: str,
        base_revision_id: uuid.UUID,
        payload: dict[str, Any],
        request_id: str,
    ):
        return self._create_revision(
            org_id=org_id, site_key=site_key, actor_sub=actor_sub,
            base_revision_id=base_revision_id, payload=payload, request_id=request_id,
            content_type_key=SITE_SETTINGS_CONTENT_TYPE,
            schema_version=SITE_SETTINGS_SCHEMA_VERSION,
            entry_key=SITE_SETTINGS_ENTRY_KEY, label="site_settings",
        )

    def create_page_home_revision(
        self, *, org_id: str, site_key: str, actor_sub: str,
        base_revision_id: uuid.UUID, payload: dict[str, Any], request_id: str,
    ):
        return self._create_revision(
            org_id=org_id, site_key=site_key, actor_sub=actor_sub,
            base_revision_id=base_revision_id, payload=payload, request_id=request_id,
            content_type_key=PAGE_HOME_CONTENT_TYPE, schema_version=PAGE_HOME_SCHEMA_VERSION,
            entry_key=PAGE_HOME_ENTRY_KEY, label="page.home",
        )

    def create_page_home_v2_revision(
        self, *, org_id: str, site_key: str, actor_sub: str,
        base_revision_id: uuid.UUID | None, payload: dict[str, Any], request_id: str,
    ):
        return self._create_revision(
            org_id=org_id, site_key=site_key, actor_sub=actor_sub,
            base_revision_id=base_revision_id, payload=payload, request_id=request_id,
            content_type_key=PAGE_HOME_CONTENT_TYPE,
            schema_version=PAGE_HOME_V2_SCHEMA_VERSION,
            entry_key=PAGE_HOME_ENTRY_KEY, label="page.home",
            validate_media=True, allow_initial=True,
        )

    def list_promotions(self, org_id: str, site_key: str):
        site = self._require_site(org_id, site_key)
        content_type = self.content_types.get(
            org_id, site.id, PROMOTION_CONTENT_TYPE, PROMOTION_SCHEMA_VERSION
        )
        if content_type is None:
            raise ServiceError(
                404, "content_type_not_found", "promotion@1 is not configured for this site"
            )
        entries = list(self.db.scalars(
            select(Entry).where(
                Entry.org_id == org_id,
                Entry.site_id == site.id,
                Entry.content_type_id == content_type.id,
                Entry.archived_at.is_(None),
            )
        ).all())
        rows = [
            (entry, self.revisions.get_head(org_id, entry.id))
            for entry in entries
        ]
        return site, content_type, sorted(
            rows,
            key=lambda row: (
                row[1].payload.get("order", 0) if row[1] is not None else 0,
                row[0].entry_key,
            ),
        )

    def get_promotion(self, org_id: str, site_key: str, legacy_id: int):
        return self._resolve_entry(
            org_id, site_key, PROMOTION_CONTENT_TYPE, PROMOTION_SCHEMA_VERSION,
            f"promotion:{legacy_id}", "promotion",
        )

    def get_promotion_entry(self, org_id: str, site_key: str, legacy_id: int):
        site, content_type, entry = self.get_promotion(org_id, site_key, legacy_id)
        return site, content_type, entry, self.revisions.get_head(org_id, entry.id)

    def create_promotion_revision(
        self, *, org_id: str, site_key: str, actor_sub: str,
        legacy_id: int, base_revision_id: uuid.UUID | None,
        payload: dict[str, Any], request_id: str,
    ):
        site = self._require_site(org_id, site_key)
        content_type = self.content_types.get(
            org_id, site.id, PROMOTION_CONTENT_TYPE, PROMOTION_SCHEMA_VERSION
        )
        if content_type is None:
            raise ServiceError(
                404, "content_type_not_found", "promotion@1 is not configured for this site"
            )
        if payload.get("id") != legacy_id:
            raise ServiceError(
                422, "promotion_id_mismatch",
                "Promotion payload id must match the stable legacy id",
            )
        entry_key = f"promotion:{legacy_id}"
        entry = self.entries.get_by_key(
            org_id, site.id, content_type.id, entry_key, for_update=True
        )
        if entry is None:
            if base_revision_id is not None:
                raise ServiceError(
                    409, "revision_conflict", "New promotion must not specify a base revision",
                    details={"expected": None, "actual": str(base_revision_id)},
                )
            entry = Entry(
                org_id=org_id, site_id=site.id,
                content_type_id=content_type.id, entry_key=entry_key,
            )
            self.db.add(entry)
            try:
                self.db.flush()
            except IntegrityError:
                self.db.rollback()
                raise ServiceError(
                    409, "revision_conflict", "Promotion was already created"
                ) from None
        return self._create_revision_for_resolved_entry(
            org_id=org_id, site=site, content_type=content_type, entry=entry,
            actor_sub=actor_sub, base_revision_id=base_revision_id,
            payload=payload, request_id=request_id, label="promotion",
            validate_media=True, allow_initial=True,
        )

    def archive_promotion(
        self, *, org_id: str, site_key: str, actor_sub: str,
        legacy_id: int, expected_revision_id: uuid.UUID, request_id: str,
    ):
        site, _, entry = self.get_promotion(org_id, site_key, legacy_id)
        locked = self.entries.lock_by_id(org_id, entry.id)
        if locked is None or locked.site_id != site.id or locked.archived_at is not None:
            raise ServiceError(404, "entry_not_found", "Promotion entry not found")
        head = self.revisions.get_head(org_id, locked.id)
        if head is None or head.id != expected_revision_id:
            raise ServiceError(
                409, "revision_conflict", "Promotion was already changed",
                details={
                    "expected": str(expected_revision_id),
                    "actual": str(head.id) if head else None,
                },
            )
        locked.archived_at = datetime.now(timezone.utc)
        self.audit.create(
            org_id=org_id, site_id=site.id, actor_sub=actor_sub,
            action="entry.archive", entity_type="entry", entity_id=str(locked.id),
            result="success", request_id=request_id,
            metadata={"entry_key": locked.entry_key, "revision_id": str(head.id)},
        )
        self.db.commit()
        self.db.refresh(locked)
        return site, locked, head

    def get_catalog_taxonomy(self, org_id: str, site_key: str):
        site, content_type, entry = self._resolve_entry(
            org_id,
            site_key,
            CATALOG_TAXONOMY_CONTENT_TYPE,
            CATALOG_TAXONOMY_SCHEMA_VERSION,
            CATALOG_TAXONOMY_ENTRY_KEY,
            "catalog.taxonomy",
        )
        return site, content_type, entry, self.revisions.get_head(org_id, entry.id)

    def create_catalog_taxonomy_revision(
        self,
        *,
        org_id: str,
        site_key: str,
        actor_sub: str,
        base_revision_id: uuid.UUID | None,
        payload: dict[str, Any],
        request_id: str,
        product_changes: list[dict[str, Any]] | None = None,
    ):
        site = self._require_site(org_id, site_key)
        taxonomy_type = self.content_types.get(
            org_id,
            site.id,
            CATALOG_TAXONOMY_CONTENT_TYPE,
            CATALOG_TAXONOMY_SCHEMA_VERSION,
        )
        if taxonomy_type is None:
            raise ServiceError(
                404, "content_type_not_found", "catalog.taxonomy@1 is not configured"
            )
        taxonomy_entry = self.entries.get_by_key(
            org_id,
            site.id,
            taxonomy_type.id,
            CATALOG_TAXONOMY_ENTRY_KEY,
            for_update=True,
        )
        if taxonomy_entry is None:
            raise ServiceError(404, "entry_not_found", "Catalog taxonomy entry not found")

        taxonomy_head = self.revisions.get_head(org_id, taxonomy_entry.id)
        if taxonomy_head is not None and taxonomy_head.id != base_revision_id:
            raise ServiceError(
                409,
                "revision_conflict",
                "Catalog taxonomy was already changed",
                details={
                    "expected": str(base_revision_id) if base_revision_id else None,
                    "actual": str(taxonomy_head.id),
                },
            )
        if taxonomy_head is None and base_revision_id is not None:
            raise ServiceError(
                409,
                "revision_conflict",
                "Catalog taxonomy has no current revision",
                details={"expected": str(base_revision_id), "actual": None},
            )

        schema_errors = validate_payload(taxonomy_type.json_schema, payload)
        if schema_errors:
            raise ServiceError(
                422,
                "schema_validation_failed",
                "Payload failed schema validation",
                details={"fields": schema_errors},
            )
        # A showcase-only edit does not reassign any products. Avoid locking
        # and loading thousands of unrelated revisions on every card move.
        if (
            taxonomy_head is not None and not product_changes
            and payload.get("categories") == taxonomy_head.payload.get("categories")
            and payload.get("showcase") != taxonomy_head.payload.get("showcase")
        ):
            return self._create_revision_for_resolved_entry(
                org_id=org_id, site=site, content_type=taxonomy_type, entry=taxonomy_entry,
                actor_sub=actor_sub, base_revision_id=base_revision_id, payload=payload,
                request_id=request_id, label="catalog.taxonomy",
            )
        taxonomy_pairs = self._taxonomy_category_pairs(payload)

        product_type = self.content_types.get(
            org_id, site.id, PRODUCT_CONTENT_TYPE, PRODUCT_SCHEMA_VERSION
        )
        if product_type is None:
            raise ServiceError(404, "content_type_not_found", "product@1 is not configured")
        product_entries = list(
            self.db.scalars(
                select(Entry)
                .where(
                    Entry.org_id == org_id,
                    Entry.site_id == site.id,
                    Entry.content_type_id == product_type.id,
                    Entry.archived_at.is_(None),
                )
                .order_by(Entry.entry_key.asc())
                .with_for_update()
            ).all()
        )

        product_heads: dict[str, tuple[Entry, Any]] = {}
        for entry in product_entries:
            head = self.revisions.get_head(org_id, entry.id)
            if head is None:
                raise ServiceError(
                    422,
                    "catalog_product_revision_required",
                    f"Product entry {entry.entry_key} has no revision",
                )
            product_id = head.payload.get("id")
            if not isinstance(product_id, str) or not PRODUCT_ID_RE.fullmatch(product_id):
                raise ServiceError(
                    422, "catalog_product_key_mismatch", "Product payload id is invalid"
                )
            if entry.entry_key != f"product:{product_id}" or product_id in product_heads:
                raise ServiceError(
                    422,
                    "catalog_product_key_mismatch",
                    "Product entry_key must match a unique payload.id",
                )
            product_heads[product_id] = (entry, head)

        changes_by_id: dict[str, dict[str, Any]] = {}
        for change in product_changes or []:
            product_id = change.get("product_id")
            if not isinstance(product_id, str) or not PRODUCT_ID_RE.fullmatch(product_id):
                raise ServiceError(422, "product_id_invalid", "Product id is invalid")
            if product_id in changes_by_id:
                raise ServiceError(
                    422,
                    "catalog_product_change_duplicate",
                    "A product can only be changed once per taxonomy save",
                    details={"product_id": product_id},
                )
            current = product_heads.get(product_id)
            if current is None:
                raise ServiceError(
                    404,
                    "entry_not_found",
                    f"Product {product_id} was not found or is already archived",
                )
            _, head = current
            expected_revision_id = change.get("expected_revision_id")
            if head.id != expected_revision_id:
                raise ServiceError(
                    409,
                    "revision_conflict",
                    f"Product {product_id} was already changed",
                    details={
                        "expected": str(expected_revision_id)
                        if expected_revision_id
                        else None,
                        "actual": str(head.id),
                    },
                )
            changes_by_id[product_id] = change

        revisions_to_create: list[tuple[Entry, Any, dict[str, Any]]] = []
        entries_to_archive: list[tuple[Entry, Any]] = []
        for product_id, change in changes_by_id.items():
            entry, head = product_heads[product_id]
            current_pair = (
                head.payload.get("category"),
                head.payload.get("subcategory"),
            )
            if current_pair in taxonomy_pairs:
                raise ServiceError(
                    422,
                    "catalog_product_not_affected",
                    f"Product {product_id} still has a category in the new taxonomy",
                    details={"product_id": product_id},
                )

            action = change.get("action")
            if action == "archive":
                if change.get("category") is not None or change.get("subcategory") is not None:
                    raise ServiceError(
                        422,
                        "catalog_product_change_invalid",
                        "Archived products must not include a replacement category",
                        details={"product_id": product_id},
                    )
                entries_to_archive.append((entry, head))
                continue

            if action != "reassign":
                raise ServiceError(
                    422,
                    "catalog_product_change_invalid",
                    "Product action must be reassign or archive",
                    details={"product_id": product_id},
                )
            category = change.get("category")
            subcategory = change.get("subcategory")
            if not isinstance(category, str) or (category, subcategory) not in taxonomy_pairs:
                raise ServiceError(
                    422,
                    "catalog_taxonomy_target_invalid",
                    "Replacement category or subcategory is missing from the new taxonomy",
                    details={"product_id": product_id},
                )
            new_payload = copy.deepcopy(head.payload)
            new_payload["category"] = category
            if subcategory is None:
                new_payload.pop("subcategory", None)
            else:
                new_payload["subcategory"] = subcategory
            product_schema_errors = validate_payload(product_type.json_schema, new_payload)
            if product_schema_errors:
                raise ServiceError(
                    422,
                    "schema_validation_failed",
                    "Updated product failed schema validation",
                    details={"fields": product_schema_errors, "product_id": product_id},
                )
            self._assert_media_refs(org_id, site.id, new_payload)
            revisions_to_create.append((entry, head, new_payload))

        archived_ids = {head.payload["id"] for _, head in entries_to_archive}
        replacement_payloads = {
            head.payload["id"]: new_payload
            for _, head, new_payload in revisions_to_create
        }
        taxonomy_mismatches: list[dict[str, Any]] = []
        for product_id, (_, head) in product_heads.items():
            if product_id in archived_ids:
                continue
            final_payload = replacement_payloads.get(product_id, head.payload)
            category = final_payload.get("category")
            subcategory = final_payload.get("subcategory")
            if not isinstance(category, str) or (category, subcategory) not in taxonomy_pairs:
                taxonomy_mismatches.append(
                    {
                        "product_id": product_id,
                        "product_name": final_payload.get("name"),
                        "category": category,
                        "subcategory": subcategory,
                    }
                )
        if taxonomy_mismatches:
            raise ServiceError(
                422,
                "catalog_taxonomy_mismatch",
                "Some products still refer to a category or subcategory missing from the current taxonomy",
                details={
                    "count": len(taxonomy_mismatches),
                    "products": taxonomy_mismatches[:20],
                },
            )

        created_product_revisions = []
        try:
            _, _, _, taxonomy_revision = self._create_revision_for_resolved_entry(
                org_id=org_id,
                site=site,
                content_type=taxonomy_type,
                entry=taxonomy_entry,
                actor_sub=actor_sub,
                base_revision_id=base_revision_id,
                payload=payload,
                request_id=request_id,
                label="catalog.taxonomy",
                allow_initial=True,
                commit=False,
            )
            for entry, head, new_payload in revisions_to_create:
                _, _, _, revision = self._create_revision_for_resolved_entry(
                    org_id=org_id,
                    site=site,
                    content_type=product_type,
                    entry=entry,
                    actor_sub=actor_sub,
                    base_revision_id=head.id,
                    payload=new_payload,
                    request_id=request_id,
                    label="product",
                    validate_media=True,
                    allow_initial=True,
                    commit=False,
                )
                created_product_revisions.append(revision)

            now = datetime.now(timezone.utc)
            for entry, head in entries_to_archive:
                locked = self.entries.lock_by_id(org_id, entry.id)
                if locked is None or locked.archived_at is not None:
                    raise ServiceError(404, "entry_not_found", "Product entry not found")
                locked.archived_at = now
                self._archive_links(site, locked)
                self.audit.create(
                    org_id=org_id,
                    site_id=site.id,
                    actor_sub=actor_sub,
                    action="entry.archive",
                    entity_type="entry",
                    entity_id=str(locked.id),
                    result="success",
                    request_id=request_id,
                    metadata={
                        "entry_key": locked.entry_key,
                        "revision_id": str(head.id),
                        "reason": "catalog_taxonomy_migration",
                    },
                )
            self.db.commit()
            self.db.refresh(taxonomy_revision)
            for revision in created_product_revisions:
                self.db.refresh(revision)
        except Exception:
            self.db.rollback()
            raise
        return site, taxonomy_type, taxonomy_entry, taxonomy_revision

    def list_products(self, org_id: str, site_key: str):
        site = self._require_site(org_id, site_key)
        content_type = self.content_types.get(
            org_id, site.id, PRODUCT_CONTENT_TYPE, PRODUCT_SCHEMA_VERSION
        )
        if content_type is None:
            raise ServiceError(
                404, "content_type_not_found", "product@1 is not configured for this site"
            )
        head_id = (
            select(Revision.id)
            .where(Revision.org_id == org_id, Revision.entry_id == Entry.id)
            .order_by(Revision.number.desc())
            .limit(1)
            .correlate(Entry)
            .scalar_subquery()
        )
        rows = list(
            self.db.execute(
                select(Entry, Revision).outerjoin(Revision, Revision.id == head_id).where(
                    Entry.org_id == org_id,
                    Entry.site_id == site.id,
                    Entry.content_type_id == content_type.id,
                    Entry.archived_at.is_(None),
                ).order_by(Entry.website_position.nulls_last(), Entry.entry_key)
            ).all()
        )
        return site, content_type, rows

    def media_variant_keys(
        self, site: SiteRef, version_ids: set[uuid.UUID]
    ) -> dict[tuple[uuid.UUID, uuid.UUID, str], str]:
        rows = self.db.execute(
            select(MediaVersion.asset_id, MediaVariant.version_id, MediaVariant.name, MediaVariant.object_key)
            .select_from(MediaVariant)
            .join(
                MediaVersion,
                (MediaVersion.org_id == MediaVariant.org_id)
                & (MediaVersion.site_id == MediaVariant.site_id)
                & (MediaVersion.id == MediaVariant.version_id),
            )
            .join(
                MediaAsset,
                (MediaAsset.org_id == MediaVersion.org_id)
                & (MediaAsset.site_id == MediaVersion.site_id)
                & (MediaAsset.id == MediaVersion.asset_id),
            )
            .where(
                MediaVariant.org_id == site.org_id,
                MediaVariant.site_id == site.id,
                MediaVariant.version_id.in_(version_ids),
                MediaAsset.archived_at.is_(None),
            )
        )
        return {(asset_id, version_id, name): key for asset_id, version_id, name, key in rows}

    def list_product_taxonomy(self, org_id: str, site_key: str):
        site = self._require_site(org_id, site_key)
        content_type = self.content_types.get(
            org_id, site.id, PRODUCT_CONTENT_TYPE, PRODUCT_SCHEMA_VERSION
        )
        if content_type is None:
            raise ServiceError(404, "content_type_not_found", "product@1 is not configured for this site")
        head_id = (
            select(Revision.id)
            .where(Revision.org_id == org_id, Revision.entry_id == Entry.id)
            .order_by(Revision.number.desc())
            .limit(1)
            .correlate(Entry)
            .scalar_subquery()
        )
        return self.db.execute(
            select(Entry.id, Entry.entry_key, Entry.website_visible, Revision.id,
                   Revision.number, Revision.payload["id"].astext,
                   Revision.payload["name"].astext, Revision.payload["category"].astext,
                   Revision.payload["subcategory"].astext)
            .outerjoin(Revision, Revision.id == head_id)
            .where(Entry.org_id == org_id, Entry.site_id == site.id,
                   Entry.content_type_id == content_type.id, Entry.archived_at.is_(None))
            .order_by(Entry.website_position.nulls_last(), Entry.entry_key)
        ).all()

    def get_product(self, org_id: str, site_key: str, product_id: str):
        if not PRODUCT_ID_RE.fullmatch(product_id):
            raise ServiceError(422, "product_id_invalid", "Product id is invalid")
        return self._resolve_entry(
            org_id,
            site_key,
            PRODUCT_CONTENT_TYPE,
            PRODUCT_SCHEMA_VERSION,
            f"product:{product_id}",
            "product",
        )

    def get_product_entry(self, org_id: str, site_key: str, product_id: str):
        site, content_type, entry = self.get_product(org_id, site_key, product_id)
        return site, content_type, entry, self.revisions.get_head(org_id, entry.id)

    def create_product_revision(
        self,
        *,
        org_id: str,
        site_key: str,
        actor_sub: str,
        product_id: str,
        base_revision_id: uuid.UUID | None,
        payload: dict[str, Any],
        request_id: str,
    ):
        if not PRODUCT_ID_RE.fullmatch(product_id):
            raise ServiceError(422, "product_id_invalid", "Product id is invalid")
        site = self._require_site(org_id, site_key)
        content_type = self.content_types.get(
            org_id, site.id, PRODUCT_CONTENT_TYPE, PRODUCT_SCHEMA_VERSION
        )
        if content_type is None:
            raise ServiceError(
                404, "content_type_not_found", "product@1 is not configured for this site"
            )
        if payload.get("id") != product_id:
            raise ServiceError(
                422,
                "product_id_mismatch",
                "Product payload id must match the stable product id",
            )
        entry_key = f"product:{product_id}"
        entry = self.entries.get_by_key(
            org_id, site.id, content_type.id, entry_key, for_update=True
        )
        if entry is None:
            if base_revision_id is not None:
                raise ServiceError(
                    409,
                    "revision_conflict",
                    "New product must not specify a base revision",
                    details={"expected": None, "actual": str(base_revision_id)},
                )
            entry = Entry(
                org_id=org_id,
                site_id=site.id,
                content_type_id=content_type.id,
                entry_key=entry_key,
                website_visible=False,
            )
            self.db.add(entry)
            try:
                self.db.flush()
            except IntegrityError:
                self.db.rollback()
                raise ServiceError(
                    409, "revision_conflict", "Product was already created"
                ) from None
        return self._create_revision_for_resolved_entry(
            org_id=org_id,
            site=site,
            content_type=content_type,
            entry=entry,
            actor_sub=actor_sub,
            base_revision_id=base_revision_id,
            payload=payload,
            request_id=request_id,
            label="product",
            validate_media=True,
            allow_initial=True,
            protect_sbis_fields=True,
        )

    def _archive_links(self, site, locked):
        if not locked.catalog_control.get("source"):
            for card in self._linked_cards(locked):
                card.archived_at = locked.archived_at
                card.website_visible = False

    def _linked_cards(self, source):
        return self.db.scalars(select(Entry).where(
            Entry.org_id == source.org_id, Entry.archived_at.is_(None),
            Entry.catalog_control["source"].astext == str(source.id),
        ).order_by(Entry.id).execution_options(populate_existing=True).with_for_update()).all()

    def _propagate_product(self, site, entry, payload, actor_sub, request_id):
        if entry.catalog_control.get("source"):
            return
        for card in self._linked_cards(entry):
            target = self.sites.get_by_id(site.org_id, card.site_id)
            schema = self.content_types.get(site.org_id, card.site_id, "product", 1)
            head = self.revisions.get_head(site.org_id, card.id)
            if not target or target.id == site.id or not schema or schema.id != card.content_type_id or not head:
                raise ServiceError(409, "invalid_link", "Проверьте связь с карточкой витрины.")
            new = shared_payload(head.payload, payload)
            if new != head.payload:
                self._create_revision_for_resolved_entry(
                    org_id=site.org_id, site=target, content_type=schema, entry=card,
                    actor_sub=actor_sub, base_revision_id=head.id, payload=new,
                    request_id=request_id, label="product", commit=False,
                )

    def archive_product(
        self,
        *,
        org_id: str,
        site_key: str,
        actor_sub: str,
        product_id: str,
        expected_revision_id: uuid.UUID,
        request_id: str,
    ):
        site, _, entry = self.get_product(org_id, site_key, product_id)
        locked = self.entries.lock_by_id(org_id, entry.id)
        if locked is None or locked.site_id != site.id or locked.archived_at is not None:
            raise ServiceError(404, "entry_not_found", "Product entry not found")
        head = self.revisions.get_head(org_id, locked.id)
        if head is None or head.id != expected_revision_id:
            raise ServiceError(
                409,
                "revision_conflict",
                "Product was already changed",
                details={
                    "expected": str(expected_revision_id),
                    "actual": str(head.id) if head else None,
                },
            )
        locked.archived_at = datetime.now(timezone.utc)
        self._archive_links(site, locked)
        self.audit.create(
            org_id=org_id,
            site_id=site.id,
            actor_sub=actor_sub,
            action="entry.archive",
            entity_type="entry",
            entity_id=str(locked.id),
            result="success",
            request_id=request_id,
            metadata={"entry_key": locked.entry_key, "revision_id": str(head.id)},
        )
        self.db.commit()
        self.db.refresh(locked)
        return site, locked, head

    def sbis_sync_products(
        self,
        *,
        org_id: str,
        site_key: str,
        actor_sub: str,
        items: list[dict[str, Any]],
        request_id: str,
    ) -> dict[str, Any]:
        """Apply price/stock/name patches. Never archives missing SKUs or publishes."""
        site = self._require_site(org_id, site_key)
        content_type = self.content_types.get(
            org_id, site.id, PRODUCT_CONTENT_TYPE, PRODUCT_SCHEMA_VERSION
        )
        if content_type is None:
            raise ServiceError(
                404, "content_type_not_found", "product@1 is not configured for this site"
            )
        updated = 0
        unchanged = 0
        missing = 0
        created_revisions: list[str] = []
        try:
            for item in items:
                if not isinstance(item, dict):
                    raise ServiceError(422, "sbis_sync_invalid", "Each sync item must be an object")
                product_id = item.get("id")
                if not isinstance(product_id, str) or not PRODUCT_ID_RE.fullmatch(product_id):
                    raise ServiceError(422, "product_id_invalid", "Product id is invalid")
                entry = self.entries.get_by_key(
                    org_id, site.id, content_type.id, f"product:{product_id}", for_update=True
                )
                if entry is None or entry.archived_at is not None:
                    missing += 1
                    continue
                head = self.revisions.get_head(org_id, entry.id)
                if head is None:
                    missing += 1
                    continue
                next_payload = merge_import(entry, head.payload, item, content_type.import_mode)
                changed = next_payload != head.payload
                if not changed:
                    unchanged += 1
                    continue
                schema_errors = validate_payload(content_type.json_schema, next_payload)
                if schema_errors:
                    raise ServiceError(
                        422,
                        "validation_failed",
                        "SBIS sync payload failed schema validation",
                        details={"fields": schema_errors, "product_id": product_id},
                    )
                revision = self.revisions.create(
                    org_id=org_id,
                    entry_id=entry.id,
                    number=head.number + 1,
                    payload=next_payload,
                    payload_checksum=payload_checksum(next_payload),
                    base_revision_id=head.id,
                    created_by=actor_sub,
                )
                self._propagate_product(site, entry, next_payload, actor_sub, request_id)
                created_revisions.append(str(revision.id))
                updated += 1
            self.audit.create(
                org_id=org_id,
                site_id=site.id,
                actor_sub=actor_sub,
                action="product.sbis_sync",
                entity_type="content_type",
                entity_id=str(content_type.id),
                result="success",
                request_id=request_id,
                metadata={
                    "updated": updated,
                    "unchanged": unchanged,
                    "missing": missing,
                    "revision_ids": created_revisions,
                },
            )
            self.db.commit()
        except ServiceError:
            self.db.rollback()
            raise
        except Exception:
            self.db.rollback()
            raise
        return {
            "updated": updated,
            "unchanged": unchanged,
            "missing": missing,
            "revision_ids": created_revisions,
        }

    def bulk_upsert_products(
        self,
        *,
        org_id: str,
        site_key: str,
        actor_sub: str,
        items: list[dict[str, Any]],
        request_id: str,
    ) -> dict[str, Any]:
        """Idempotent product upserts. Never archives missing SKUs or publishes."""
        site = self._require_site(org_id, site_key)
        content_type = self.content_types.get(
            org_id, site.id, PRODUCT_CONTENT_TYPE, PRODUCT_SCHEMA_VERSION
        )
        if content_type is None:
            raise ServiceError(
                404, "content_type_not_found", "product@1 is not configured for this site"
            )
        excluded_keys, excluded_ids = excluded_products(self.db, org_id, site.id, content_type.id)
        skipped = []
        created = 0
        updated = 0
        unchanged = 0
        created_revisions: list[str] = []
        try:
            for item in items:
                if not isinstance(item, dict):
                    raise ServiceError(
                        422, "bulk_upsert_invalid", "Each upsert item must be an object"
                    )
                item = dict(item)
                has_expected_revision = "_expected_revision_id" in item
                expected_revision = item.pop("_expected_revision_id", None)
                if has_expected_revision and expected_revision is not None:
                    try:
                        expected_revision = uuid.UUID(str(expected_revision))
                    except (ValueError, TypeError, AttributeError):
                        raise ServiceError(422, "bulk_upsert_invalid", "Invalid expected revision") from None
                product_id = item.get("id")
                if not isinstance(product_id, str) or not PRODUCT_ID_RE.fullmatch(product_id):
                    raise ServiceError(422, "product_id_invalid", "Product id is invalid")
                entry_key = f"product:{product_id}"
                entry = self.entries.get_by_key(
                    org_id, site.id, content_type.id, entry_key, for_update=True
                )
                head = self.revisions.get_head(org_id, entry.id) if entry is not None else None
                if entry is None and content_type.import_mode == "off":
                    skipped.append({"id": product_id, "reason": "disabled"})
                    continue
                if entry is None and (entry_key in excluded_keys or str(item.get("sbisId")) in excluded_ids):
                    skipped.append({"id": product_id, "reason": "archived"})
                    continue
                if head and has_expected_revision and expected_revision is None:
                    # Multiple incoming rows can resolve to the same generated key.
                    skipped.append({"id": product_id, "reason": "duplicate"})
                    continue
                if has_expected_revision and (head.id if head is not None else None) != expected_revision:
                    raise ServiceError(
                        409, "revision_conflict", "Product changed during SBIS import; retry the import",
                        details={"products": [{"id": product_id}], "expected": str(expected_revision) if expected_revision else None,
                                 "actual": str(head.id) if head else None},
                    )
                if entry is not None and entry.archived_at is not None:
                    raise ServiceError(
                        409,
                        "entry_archived",
                        "Archived products cannot be upserted via SBIS sync",
                        details={"product_id": product_id},
                    )
                if head is None:
                    if entry is not None:
                        entry.website_visible = False
                    next_payload = copy.deepcopy(item)
                    if "gallery" not in next_payload:
                        next_payload["gallery"] = []
                    if "features" not in next_payload:
                        next_payload["features"] = []
                    normalize_product_payload_for_schema(next_payload)
                    schema_errors = validate_payload(content_type.json_schema, next_payload)
                    if schema_errors:
                        raise ServiceError(
                            422,
                            "validation_failed",
                            "Bulk upsert payload failed schema validation",
                            details={"fields": schema_errors, "product_id": product_id},
                        )
                    if entry is None:
                        entry = Entry(
                            org_id=org_id,
                            site_id=site.id,
                            content_type_id=content_type.id,
                            entry_key=entry_key,
                            website_visible=False,
                        )
                        self.db.add(entry)
                        try:
                            self.db.flush()
                        except IntegrityError:
                            self.db.rollback()
                            raise ServiceError(
                                409, "revision_conflict", "Product was already created"
                            ) from None
                    revision = self.revisions.create(
                        org_id=org_id,
                        entry_id=entry.id,
                        number=1,
                        payload=next_payload,
                        payload_checksum=payload_checksum(next_payload),
                        base_revision_id=None,
                        created_by=actor_sub,
                    )
                    created_revisions.append(str(revision.id))
                    created += 1
                    continue

                next_payload = merge_import(entry, head.payload, item, content_type.import_mode)
                if next_payload == head.payload:
                    unchanged += 1
                    continue
                if "gallery" not in next_payload:
                    next_payload["gallery"] = []
                normalize_product_payload_for_schema(next_payload)
                if next_payload.get("id") != product_id:
                    raise ServiceError(
                        422,
                        "product_id_mismatch",
                        "Product payload id must match the stable product id",
                    )
                if payload_checksum(next_payload) == head.payload_checksum:
                    unchanged += 1
                    continue
                schema_errors = validate_payload(content_type.json_schema, next_payload)
                if schema_errors:
                    raise ServiceError(
                        422,
                        "validation_failed",
                        "Bulk upsert payload failed schema validation",
                        details={"fields": schema_errors, "product_id": product_id},
                    )
                revision = self.revisions.create(
                    org_id=org_id,
                    entry_id=entry.id,
                    number=head.number + 1,
                    payload=next_payload,
                    payload_checksum=payload_checksum(next_payload),
                    base_revision_id=head.id,
                    created_by=actor_sub,
                )
                self._propagate_product(site, entry, next_payload, actor_sub, request_id)
                created_revisions.append(str(revision.id))
                updated += 1
            self.audit.create(
                org_id=org_id,
                site_id=site.id,
                actor_sub=actor_sub,
                action="product.bulk_upsert",
                entity_type="content_type",
                entity_id=str(content_type.id),
                result="success",
                request_id=request_id,
                metadata={
                    "created": created, "skipped": skipped,
                    "updated": updated,
                    "unchanged": unchanged,
                    "revision_ids": created_revisions,
                },
            )
            self.db.commit()
        except ServiceError:
            self.db.rollback()
            raise
        except Exception:
            self.db.rollback()
            raise
        return {
            "created": created, "skipped": skipped,
            "updated": updated,
            "unchanged": unchanged,
            "revision_ids": created_revisions,
        }

    def set_product_order(
        self, *, org_id: str, site_key: str, actor_sub: str,
        expected_ids: list[uuid.UUID], ordered_ids: list[uuid.UUID], request_id: str,
    ) -> dict[str, int]:
        site = self._require_site(org_id, site_key)
        if self.sites.lock_by_id(org_id, site.id) is None:
            raise ServiceError(404, "site_not_found", "Site not found")
        product_type = self.content_types.get(
            org_id, site.id, PRODUCT_CONTENT_TYPE, PRODUCT_SCHEMA_VERSION
        )
        if product_type is None:
            raise ServiceError(404, "content_type_not_found", "Product type not found")
        try:
            entries = self.db.scalars(
                select(Entry).where(
                    Entry.org_id == org_id, Entry.site_id == site.id,
                    Entry.content_type_id == product_type.id, Entry.archived_at.is_(None),
                ).order_by(Entry.website_position.nulls_last(), Entry.entry_key).with_for_update()
            ).all()
            by_id = {entry.id: entry for entry in entries if entry.website_visible}
            if list(by_id) != expected_ids:
                raise ServiceError(409, "product_order_changed", "Catalog selection or order changed")
            if len(ordered_ids) != len(by_id) or set(ordered_ids) != set(by_id):
                raise ServiceError(422, "product_order_invalid", "Expected each visible product once")
            # Preserve the slots of hidden products when they return to the site.
            ordered = iter(ordered_ids)
            for position, entry in enumerate(entries):
                target = by_id[next(ordered)] if entry.website_visible else entry
                target.website_position = position
            self.audit.create(
                org_id=org_id, site_id=site.id, actor_sub=actor_sub,
                action="product.order_update", entity_type="content_type",
                entity_id=str(product_type.id), result="success",
                request_id=request_id, metadata={"count": len(by_id)},
            )
            self.db.commit()
            return {"count": len(by_id)}
        except Exception:
            self.db.rollback()
            raise

    def set_products_visibility(
        self,
        *,
        org_id: str,
        site_key: str,
        actor_sub: str,
        items: list[dict[str, Any]],
        request_id: str,
    ) -> dict[str, int]:
        site = self._require_site(org_id, site_key)
        content_type = self.content_types.get(
            org_id, site.id, PRODUCT_CONTENT_TYPE, PRODUCT_SCHEMA_VERSION
        )
        if content_type is None:
            raise ServiceError(
                404, "content_type_not_found", "product@1 is not configured for this site"
            )
        if self.sites.lock_by_id(org_id, site.id) is None:
            raise ServiceError(404, "site_not_found", f"Site '{site_key}' not found")

        changes_by_id: dict[str, dict[str, Any]] = {}
        for change in items:
            product_id = change.get("product_id")
            if not isinstance(product_id, str) or not PRODUCT_ID_RE.fullmatch(product_id):
                raise ServiceError(422, "product_id_invalid", "Product id is invalid")
            if product_id in changes_by_id:
                raise ServiceError(
                    422,
                    "product_visibility_duplicate",
                    "A product can only be selected once per update",
                    details={"product_id": product_id},
                )
            changes_by_id[product_id] = change

        entry_keys = [f"product:{product_id}" for product_id in changes_by_id]
        entries = list(
            self.db.scalars(
                select(Entry)
                .where(
                    Entry.org_id == org_id,
                    Entry.site_id == site.id,
                    Entry.content_type_id == content_type.id,
                    Entry.archived_at.is_(None),
                    Entry.entry_key.in_(entry_keys),
                )
                .order_by(Entry.entry_key.asc())
                .with_for_update()
            ).all()
        )
        entries_by_id = {
            entry.entry_key.removeprefix("product:"): entry for entry in entries
        }

        updated = 0
        unchanged = 0
        try:
            for product_id in sorted(changes_by_id):
                change = changes_by_id[product_id]
                entry = entries_by_id.get(product_id)
                if entry is None:
                    raise ServiceError(
                        404,
                        "entry_not_found",
                        f"Product {product_id} was not found or is archived",
                    )
                head = self.revisions.get_head(org_id, entry.id)
                if head is None:
                    raise ServiceError(
                        422,
                        "catalog_product_revision_required",
                        f"Product {product_id} has no revision",
                    )
                if head.id != change.get("expected_revision_id"):
                    raise ServiceError(
                        409,
                        "revision_conflict",
                        f"Product {product_id} was already changed",
                        details={
                            "expected": str(change.get("expected_revision_id")),
                            "actual": str(head.id),
                        },
                    )
                if entry.website_visible != change.get("expected_website_visible"):
                    raise ServiceError(
                        409,
                        "product_visibility_conflict",
                        f"Website visibility for product {product_id} was already changed",
                        details={
                            "expected": str(change.get("expected_website_visible")),
                            "actual": str(entry.website_visible),
                        },
                    )
                website_visible = change.get("website_visible")
                if not isinstance(website_visible, bool):
                    raise ServiceError(
                        422,
                        "product_visibility_invalid",
                        "Website visibility must be a boolean",
                        details={"product_id": product_id},
                    )
                if entry.website_visible == website_visible:
                    unchanged += 1
                    continue
                entry.website_visible = website_visible
                updated += 1

            self.audit.create(
                org_id=org_id,
                site_id=site.id,
                actor_sub=actor_sub,
                action="product.visibility_update",
                entity_type="content_type",
                entity_id=str(content_type.id),
                result="success",
                request_id=request_id,
                metadata={"updated": updated, "unchanged": unchanged},
            )
            self.db.commit()
        except ServiceError:
            self.db.rollback()
            raise
        except Exception:
            self.db.rollback()
            raise
        return {"updated": updated, "unchanged": unchanged}

    def list_articles(self, org_id: str, site_key: str):
        site = self._require_site(org_id, site_key)
        content_type = self.content_types.get(
            org_id, site.id, ARTICLE_CONTENT_TYPE, ARTICLE_SCHEMA_VERSION
        )
        if content_type is None:
            raise ServiceError(
                404, "content_type_not_found", "article@1 is not configured for this site"
            )
        entries = list(
            self.db.scalars(
                select(Entry).where(
                    Entry.org_id == org_id,
                    Entry.site_id == site.id,
                    Entry.content_type_id == content_type.id,
                    Entry.archived_at.is_(None),
                ).order_by(Entry.entry_key.asc())
            ).all()
        )
        rows = []
        for entry in entries:
            head = self.revisions.get_head(org_id, entry.id)
            if head is not None:
                rows.append((entry, head))
        return site, content_type, rows

    def get_article(self, org_id: str, site_key: str, slug: str):
        if not isinstance(slug, str) or not ARTICLE_SLUG_RE.fullmatch(slug):
            raise ServiceError(422, "article_slug_invalid", "Article slug is invalid")
        site = self._require_site(org_id, site_key)
        content_type = self.content_types.get(
            org_id, site.id, ARTICLE_CONTENT_TYPE, ARTICLE_SCHEMA_VERSION
        )
        if content_type is None:
            raise ServiceError(
                404, "content_type_not_found", "article@1 is not configured for this site"
            )
        entry = self.entries.get_by_key(
            org_id, site.id, content_type.id, f"article:{slug}"
        )
        if entry is None or entry.archived_at is not None:
            raise ServiceError(404, "entry_not_found", "Article entry not found")
        return site, content_type, entry, self.revisions.get_head(org_id, entry.id)

    def upsert_article(
        self,
        *,
        org_id: str,
        site_key: str,
        actor_sub: str,
        payload: dict[str, Any],
        request_id: str,
    ) -> dict[str, Any]:
        """Idempotent single-article upsert. Never bulk-deletes.

        Does not create a release by itself; machine callers trigger blog release
        via request_blog_release_after_article_sync after a successful write.
        """
        if not isinstance(payload, dict):
            raise ServiceError(422, "article_invalid", "Article payload must be an object")
        slug = payload.get("slug")
        if not isinstance(slug, str) or not ARTICLE_SLUG_RE.fullmatch(slug):
            raise ServiceError(422, "article_slug_invalid", "Article slug is invalid")
        site = self._require_site(org_id, site_key)
        content_type = self.content_types.get(
            org_id, site.id, ARTICLE_CONTENT_TYPE, ARTICLE_SCHEMA_VERSION
        )
        if content_type is None:
            raise ServiceError(
                404, "content_type_not_found", "article@1 is not configured for this site"
            )
        entry_key = f"article:{slug}"
        try:
            entry = self.entries.get_by_key(
                org_id, site.id, content_type.id, entry_key, for_update=True
            )
            if entry is not None and entry.archived_at is not None:
                raise ServiceError(
                    409,
                    "entry_archived",
                    "Archived articles cannot be upserted; restore is not supported via sync",
                    details={"slug": slug},
                )
            head = self.revisions.get_head(org_id, entry.id) if entry is not None else None
            next_payload = copy.deepcopy(payload)
            schema_errors = validate_payload(content_type.json_schema, next_payload)
            if schema_errors:
                raise ServiceError(
                    422,
                    "validation_failed",
                    "Article payload failed schema validation",
                    details={"fields": schema_errors, "slug": slug},
                )
            if head is None:
                if entry is None:
                    entry = Entry(
                        org_id=org_id,
                        site_id=site.id,
                        content_type_id=content_type.id,
                        entry_key=entry_key,
                    )
                    self.db.add(entry)
                    try:
                        self.db.flush()
                    except IntegrityError:
                        self.db.rollback()
                        raise ServiceError(
                            409, "revision_conflict", "Article was already created"
                        ) from None
                revision = self.revisions.create(
                    org_id=org_id,
                    entry_id=entry.id,
                    number=1,
                    payload=next_payload,
                    payload_checksum=payload_checksum(next_payload),
                    base_revision_id=None,
                    created_by=actor_sub,
                )
                status = "created"
            else:
                if head.payload.get("slug") != slug or next_payload.get("slug") != slug:
                    raise ServiceError(
                        422,
                        "article_slug_immutable",
                        "Article slug is immutable",
                        details={"slug": slug},
                    )
                if payload_checksum(next_payload) == head.payload_checksum:
                    self.audit.create(
                        org_id=org_id,
                        site_id=site.id,
                        actor_sub=actor_sub,
                        action="article.upsert",
                        entity_type="entry",
                        entity_id=str(entry.id),
                        result="success",
                        request_id=request_id,
                        metadata={
                            "slug": slug,
                            "status": "unchanged",
                            "revision_id": str(head.id),
                        },
                    )
                    self.db.commit()
                    return {
                        "status": "unchanged",
                        "slug": slug,
                        "entry_id": str(entry.id),
                        "revision_id": str(head.id),
                        "revision_number": head.number,
                    }
                revision = self.revisions.create(
                    org_id=org_id,
                    entry_id=entry.id,
                    number=head.number + 1,
                    payload=next_payload,
                    payload_checksum=payload_checksum(next_payload),
                    base_revision_id=head.id,
                    created_by=actor_sub,
                )
                status = "updated"
            self.audit.create(
                org_id=org_id,
                site_id=site.id,
                actor_sub=actor_sub,
                action="article.upsert",
                entity_type="entry",
                entity_id=str(entry.id),
                result="success",
                request_id=request_id,
                metadata={
                    "slug": slug,
                    "status": status,
                    "revision_id": str(revision.id),
                },
            )
            self.db.commit()
        except ServiceError:
            self.db.rollback()
            raise
        except Exception:
            self.db.rollback()
            raise
        return {
            "status": status,
            "slug": slug,
            "entry_id": str(entry.id),
            "revision_id": str(revision.id),
            "revision_number": revision.number,
        }

    def archive_article(
        self,
        *,
        org_id: str,
        site_key: str,
        actor_sub: str,
        slug: str,
        expected_revision_id: uuid.UUID | None,
        request_id: str,
    ):
        site, _, entry, head = self.get_article(org_id, site_key, slug)
        locked = self.entries.lock_by_id(org_id, entry.id)
        if locked is None or locked.site_id != site.id or locked.archived_at is not None:
            raise ServiceError(404, "entry_not_found", "Article entry not found")
        current = self.revisions.get_head(org_id, locked.id)
        if current is None:
            raise ServiceError(404, "entry_not_found", "Article entry not found")
        if expected_revision_id is not None and current.id != expected_revision_id:
            raise ServiceError(
                409,
                "revision_conflict",
                "Article was already changed",
                details={
                    "expected": str(expected_revision_id),
                    "actual": str(current.id),
                },
            )
        locked.archived_at = datetime.now(timezone.utc)
        self.audit.create(
            org_id=org_id,
            site_id=site.id,
            actor_sub=actor_sub,
            action="entry.archive",
            entity_type="entry",
            entity_id=str(locked.id),
            result="success",
            request_id=request_id,
            metadata={"entry_key": locked.entry_key, "revision_id": str(current.id)},
        )
        self.db.commit()
        self.db.refresh(locked)
        return site, locked, current

    def create_blog_release(
        self,
        *,
        org_id: str,
        site_key: str,
        actor_sub: str,
        expected_observed_release_id: uuid.UUID | None,
        request_id: str,
        allow_empty: bool = False,
    ) -> tuple[Release, list[ReleaseItem]]:
        site = self._require_release_site(org_id, site_key)
        article_type = self.content_types.get(
            org_id, site.id, ARTICLE_CONTENT_TYPE, ARTICLE_SCHEMA_VERSION
        )
        if article_type is None:
            raise ServiceError(404, "content_type_not_found", "article@1 is not configured")
        article_entries = list(
            self.db.scalars(
                select(Entry)
                .where(
                    Entry.org_id == org_id,
                    Entry.site_id == site.id,
                    Entry.content_type_id == article_type.id,
                    Entry.archived_at.is_(None),
                )
                .order_by(Entry.entry_key.asc())
            ).all()
        )
        if not article_entries:
            if not allow_empty:
                raise ServiceError(
                    422,
                    "blog_articles_required",
                    "At least one article revision is required",
                )
            return self._create_release_transaction(
                org_id=org_id,
                site=site,
                resolved_items=[],
                actor_sub=actor_sub,
                expected_observed_release_id=expected_observed_release_id,
                request_id=request_id,
                audit_action="release.create",
                rollback_of_id=None,
                snapshot_entries=[],
                snapshot_assets=[],
                require_current_revisions=False,
                stream=RELEASE_STREAM_BLOG,
                renderer_contract=RENDERER_CONTRACT_BLOG,
            )
        resolved: list[tuple[Any, Entry, Any]] = []
        slugs: set[str] = set()
        for entry in article_entries:
            head = self.revisions.get_head(org_id, entry.id)
            if head is None:
                raise ServiceError(
                    422,
                    "blog_article_revision_required",
                    f"Article entry {entry.entry_key} has no revision",
                )
            slug = head.payload.get("slug")
            expected_key = f"article:{slug}"
            if not isinstance(slug, str) or entry.entry_key != expected_key:
                raise ServiceError(
                    422,
                    "blog_article_key_mismatch",
                    "Article entry_key must match payload.slug",
                )
            if slug in slugs:
                raise ServiceError(
                    422, "blog_article_duplicate", "Blog articles must have unique slugs"
                )
            slugs.add(slug)
            resolved.append(
                self._resolve_current_release_revision(
                    org_id, site.id, article_type, entry, head.id
                )
            )
        return self._create_release_transaction(
            org_id=org_id,
            site=site,
            resolved_items=resolved,
            actor_sub=actor_sub,
            expected_observed_release_id=expected_observed_release_id,
            request_id=request_id,
            audit_action="release.create",
            rollback_of_id=None,
            snapshot_entries=None,
            snapshot_assets=[],
            require_current_revisions=True,
            stream=RELEASE_STREAM_BLOG,
            renderer_contract=RENDERER_CONTRACT_BLOG,
        )

    def request_blog_release_after_article_sync(
        self,
        *,
        org_id: str,
        site_key: str,
        actor_sub: str,
        request_id: str,
        allow_empty: bool = False,
    ) -> tuple[Release, list[ReleaseItem]]:
        """Create a blog release for article-sync machine writes.

        Retries once on observed-deployment conflict. Does not grant general
        CMS publish; scoped to the blog stream only.
        """
        site = self._require_release_site(org_id, site_key)
        observed = self.observed.get(
            org_id, site.id, RELEASE_ENVIRONMENT_PRODUCTION, stream=RELEASE_STREAM_BLOG
        )
        expected = observed.release_id if observed is not None else None
        try:
            return self.create_blog_release(
                org_id=org_id,
                site_key=site_key,
                actor_sub=actor_sub,
                expected_observed_release_id=expected,
                request_id=request_id,
                allow_empty=allow_empty,
            )
        except ServiceError as exc:
            if exc.code != "deployment_conflict":
                raise
            observed = self.observed.get(
                org_id, site.id, RELEASE_ENVIRONMENT_PRODUCTION, stream=RELEASE_STREAM_BLOG
            )
            expected = observed.release_id if observed is not None else None
            return self.create_blog_release(
                org_id=org_id,
                site_key=site_key,
                actor_sub=actor_sub,
                expected_observed_release_id=expected,
                request_id=request_id,
                allow_empty=allow_empty,
            )

    def get_blog_release(
        self, org_id: str, site_key: str, release_id: uuid.UUID
    ) -> tuple[Release, list[ReleaseItem]]:
        site = self._require_release_site(org_id, site_key)
        release = self.releases.get_by_id(org_id, site.id, release_id)
        if release is None or getattr(release, "stream", "content") != RELEASE_STREAM_BLOG:
            raise ServiceError(404, "release_not_found", "Blog release not found")
        items = self.release_items.list_for_release(org_id, release.id)
        return release, items

    def create_page_home_preview(
        self, *, org_id: str, site_key: str, actor_sub: str,
        revision_id: uuid.UUID, renderer_build: str, request_id: str,
    ) -> PreviewSnapshot:
        if org_id != "wcb" or site_key != "worldcashbox":
            raise ServiceError(404, "site_not_found", "Preview target not configured")
        if not re.fullmatch(r"[0-9a-fA-F]{40}", renderer_build):
            raise ServiceError(503, "preview_unavailable", "Site renderer is not configured")
        site, content_type, entry = self._resolve_entry(
            org_id, site_key, PAGE_HOME_CONTENT_TYPE, PAGE_HOME_V2_SCHEMA_VERSION,
            PAGE_HOME_ENTRY_KEY, "page.home",
        )
        revision = self.revisions.get_by_id(org_id, revision_id)
        if revision is None or revision.entry_id != entry.id:
            raise ServiceError(404, "revision_not_found", "Revision not found")
        if payload_checksum(revision.payload) != revision.payload_checksum:
            raise ServiceError(409, "revision_checksum_mismatch", "Revision integrity check failed")
        if validate_payload(content_type.json_schema, revision.payload):
            raise ServiceError(409, "revision_schema_mismatch", "Revision no longer matches schema")

        public_payload = self._home_v2_preview_payload(
            org_id, site.id, revision.payload,
        )
        return self._persist_preview_snapshot(
            org_id=org_id,
            site=site,
            entry=entry,
            revision=revision,
            actor_sub=actor_sub,
            request_id=request_id,
            renderer_build=renderer_build,
            renderer_contract=RENDERER_CONTRACT_V2,
            route="/",
            public_payload=public_payload,
        )

    def create_article_preview(
        self,
        *,
        org_id: str,
        site_key: str,
        slug: str,
        actor_sub: str,
        revision_id: uuid.UUID,
        renderer_build: str,
        request_id: str,
    ) -> PreviewSnapshot:
        if org_id != "wcb" or site_key != "worldcashbox":
            raise ServiceError(404, "site_not_found", "Preview target not configured")
        if not re.fullmatch(r"[0-9a-fA-F]{40}", renderer_build):
            raise ServiceError(503, "preview_unavailable", "Site renderer is not configured")
        if not isinstance(slug, str) or not ARTICLE_SLUG_RE.fullmatch(slug):
            raise ServiceError(422, "article_slug_invalid", "Article slug is invalid")
        site, content_type, entry, _head = self.get_article(org_id, site_key, slug)
        revision = self.revisions.get_by_id(org_id, revision_id)
        if revision is None or revision.entry_id != entry.id:
            raise ServiceError(404, "revision_not_found", "Revision not found")
        if payload_checksum(revision.payload) != revision.payload_checksum:
            raise ServiceError(409, "revision_checksum_mismatch", "Revision integrity check failed")
        if validate_payload(content_type.json_schema, revision.payload):
            raise ServiceError(409, "revision_schema_mismatch", "Revision no longer matches schema")
        payload_slug = revision.payload.get("slug")
        if payload_slug != slug:
            raise ServiceError(
                422,
                "article_slug_mismatch",
                "Revision payload.slug must match the preview path slug",
            )
        public_payload = {"article": copy.deepcopy(revision.payload)}
        return self._persist_preview_snapshot(
            org_id=org_id,
            site=site,
            entry=entry,
            revision=revision,
            actor_sub=actor_sub,
            request_id=request_id,
            renderer_build=renderer_build,
            renderer_contract=RENDERER_CONTRACT_BLOG,
            route=f"/blog/{slug}",
            public_payload=public_payload,
        )

    def _persist_preview_snapshot(
        self,
        *,
        org_id: str,
        site,
        entry,
        revision,
        actor_sub: str,
        request_id: str,
        renderer_build: str,
        renderer_contract: str,
        route: str,
        public_payload: dict[str, Any],
    ) -> PreviewSnapshot:
        now = datetime.now(timezone.utc)
        preview_id = uuid.uuid4()
        expires_at = now + timedelta(minutes=10)
        baseline = {
            "renderer_build": renderer_build.lower(),
            "non_editorial_slots": "site-local-live",
        }
        snapshot = {
            "preview_id": str(preview_id),
            "org_id": org_id,
            "site_key": site.site_key,
            "environment": "preview",
            "renderer_contract": renderer_contract,
            "route": route,
            "revision_id": str(revision.id),
            "baseline": baseline,
            "baseline_checksum": payload_checksum(baseline),
            "payload": public_payload,
            "payload_checksum": payload_checksum(public_payload),
            "expires_at": expires_at.isoformat().replace("+00:00", "Z"),
        }
        snapshot["snapshot_checksum"] = payload_checksum(snapshot)
        preview = PreviewSnapshot(
            id=preview_id, org_id=org_id, site_id=site.id, entry_id=entry.id,
            revision_id=revision.id, snapshot=snapshot,
            snapshot_checksum=payload_checksum(snapshot), created_by=actor_sub,
            expires_at=expires_at,
        )
        self.db.add(preview)
        self.audit.create(
            org_id=org_id, site_id=site.id, actor_sub=actor_sub,
            action="preview.create", entity_type="preview_snapshot",
            entity_id=str(preview_id), result="success", request_id=request_id,
            metadata={
                "revision_id": str(revision.id),
                "snapshot_checksum": preview.snapshot_checksum,
                "renderer_contract": renderer_contract,
                "route": route,
            },
        )
        try:
            self.db.commit()
            self.db.refresh(preview)
        except Exception:
            self.db.rollback()
            raise
        return preview

    def get_preview(
        self, *, org_id: str, site_key: str, preview_id: uuid.UUID,
    ) -> PreviewSnapshot:
        site = self._require_site(org_id, site_key)
        preview = self.db.scalar(select(PreviewSnapshot).where(
            PreviewSnapshot.id == preview_id,
            PreviewSnapshot.org_id == org_id,
            PreviewSnapshot.site_id == site.id,
        ))
        if preview is None:
            raise ServiceError(404, "preview_not_found", "Preview not found")
        if preview.expires_at <= datetime.now(timezone.utc):
            raise ServiceError(410, "preview_expired", "Preview has expired")
        if payload_checksum(preview.snapshot) != preview.snapshot_checksum:
            raise ServiceError(409, "preview_checksum_mismatch", "Preview integrity check failed")
        return preview

    def get_page_home_preview(
        self, *, org_id: str, site_key: str, preview_id: uuid.UUID,
    ) -> PreviewSnapshot:
        preview = self.get_preview(
            org_id=org_id, site_key=site_key, preview_id=preview_id,
        )
        if preview.snapshot.get("renderer_contract") not in {
            RENDERER_CONTRACT_V1,
            RENDERER_CONTRACT_V2,
        }:
            raise ServiceError(404, "preview_not_found", "Preview not found")
        return preview

    def _home_v2_preview_payload(
        self, org_id: str, site_id: uuid.UUID, payload: dict[str, Any],
    ) -> dict[str, Any]:
        """Project page.home@2 revision into a public hero snapshot with media URLs."""
        hero = payload.get("hero")
        if not isinstance(hero, dict) or not isinstance(hero.get("media"), dict):
            raise ServiceError(
                422, "preview_media_required",
                "Preview requires hero.media.left and hero.media.right",
            )
        media = hero["media"]
        left_ref = media.get("left")
        right_ref = media.get("right")
        if not isinstance(left_ref, dict) or not isinstance(right_ref, dict):
            raise ServiceError(
                422, "preview_media_required",
                "Preview requires hero.media.left and hero.media.right",
            )
        assets = self._release_assets(
            org_id,
            site_id,
            [(None, None, SimpleNamespace(payload=payload))],
        )
        by_key = {
            (item["asset_id"], item["version_id"], item["variant"]): item
            for item in assets
        }

        def resolve_side(ref: dict[str, Any], side: str) -> dict[str, str]:
            try:
                key = (str(ref["asset_id"]), str(ref["version_id"]), str(ref["variant"]))
                alt = str(ref["alt"])
            except (KeyError, TypeError, ValueError) as exc:
                raise ServiceError(
                    422, "preview_media_required",
                    f"Preview hero.media.{side} is incomplete",
                ) from exc
            asset = by_key.get(key)
            if asset is None:
                raise ServiceError(
                    422, "media_reference_not_ready",
                    f"Preview hero.media.{side} must resolve to a ready media variant",
                )
            return {"src": asset["url"], "alt": alt}

        return {
            "hero": {
                "eyebrow": hero["eyebrow"],
                "title_line_1": hero["title_line_1"],
                "title_line_2": hero["title_line_2"],
                "lead": hero["lead"],
                "supporting_line": hero["supporting_line"],
                "primary_cta_label": hero["primary_cta_label"],
                "secondary_cta_label": hero["secondary_cta_label"],
                "benefits": copy.deepcopy(hero["benefits"]),
                "media": {
                    "left": resolve_side(left_ref, "left"),
                    "right": resolve_side(right_ref, "right"),
                },
            }
        }

    def _create_revision(
        self, *, org_id: str, site_key: str, actor_sub: str,
        base_revision_id: uuid.UUID | None, payload: dict[str, Any], request_id: str,
        content_type_key: str, schema_version: int, entry_key: str, label: str,
        validate_media: bool = False, allow_initial: bool = False,
    ):
        site, content_type, entry = self._resolve_entry(
            org_id, site_key, content_type_key, schema_version, entry_key, label
        )
        return self._create_revision_for_resolved_entry(
            org_id=org_id, site=site, content_type=content_type, entry=entry,
            actor_sub=actor_sub, base_revision_id=base_revision_id,
            payload=payload, request_id=request_id, label=label,
            validate_media=validate_media, allow_initial=allow_initial,
        )

    def _create_revision_for_resolved_entry(
        self, *, org_id: str, site, content_type, entry, actor_sub: str,
        base_revision_id: uuid.UUID | None, payload: dict[str, Any],
        request_id: str, label: str, validate_media: bool = False,
        allow_initial: bool = False, commit: bool = True, protect_sbis_fields: bool = False,
    ):
        errors = validate_payload(content_type.json_schema, payload)
        if errors:
            raise ServiceError(
                422,
                "schema_validation_failed",
                "Payload failed schema validation",
                details={"fields": errors},
            )
        if validate_media:
            self._assert_media_refs(org_id, site.id, payload)

        # Serialize writers on the entry row; uniqueness remains the final guard.
        locked_entry = self.entries.lock_by_id(org_id, entry.id)
        if locked_entry is None or locked_entry.archived_at is not None:
            raise ServiceError(404, "entry_not_found", f"{label} entry not found")

        head = self.revisions.get_head(org_id, locked_entry.id)
        if head is None:
            if not allow_initial or base_revision_id is not None:
                raise ServiceError(404, "revision_not_found", "Entry has no revisions")
            previous_payload = None
            previous_checksum = None
            previous_id = None
            next_number = 1
        else:
            if head.id != base_revision_id:
                raise ServiceError(
                    409,
                    "revision_conflict",
                    "Entry was already changed",
                    details={
                        "expected": str(base_revision_id) if base_revision_id else None,
                        "actual": str(head.id),
                    },
                )
            previous_payload = dict(head.payload)
            if protect_sbis_fields:
                if locked_entry.catalog_control.get("source") and any(
                    previous_payload.get(k) != payload.get(k) for k in SHARED
                ):
                    raise ServiceError(409, "linked_product", "Общие поля меняются в основной карточке.")
                changed_fields = sbis_owned_changes(previous_payload, payload)
                if changed_fields:
                    raise ServiceError(
                        422,
                        "sbis_owned_fields",
                        "Нельзя менять идентификаторы связи со СБИС.",
                        details={"fields": [{"field": field, "message": "Изменяется в СБИС"} for field in changed_fields]},
                    )
            previous_checksum = head.payload_checksum
            previous_id = head.id
            next_number = head.number + 1

        checksum = payload_checksum(payload)

        try:
            revision = self.revisions.create(
                org_id=org_id,
                entry_id=locked_entry.id,
                number=next_number,
                payload=payload,
                payload_checksum=checksum,
                base_revision_id=base_revision_id,
                created_by=actor_sub,
            )
            self.audit.create(
                org_id=org_id,
                site_id=site.id,
                actor_sub=actor_sub,
                action="revision.create",
                entity_type="revision",
                entity_id=str(revision.id),
                result="success",
                request_id=request_id,
                metadata={
                    "entry_id": str(locked_entry.id),
                    "content_type": content_type.key,
                    "schema_version": content_type.schema_version,
                    "revision_number": revision.number,
                    "base_revision_id": str(base_revision_id) if base_revision_id else None,
                    "payload_checksum": checksum,
                },
            )
            if content_type.key == "product":
                self._propagate_product(site, locked_entry, payload, actor_sub, request_id)
            if commit:
                self.db.commit()
                self.db.refresh(revision)
        except IntegrityError:
            self.db.rollback()
            actual = self.revisions.get_head(org_id, locked_entry.id)
            raise ServiceError(
                409,
                "revision_conflict",
                "Entry was already changed",
                details={
                    "expected": str(base_revision_id) if base_revision_id else None,
                    "actual": str(actual.id) if actual else str(base_revision_id),
                },
            ) from None
        except Exception:
            self.db.rollback()
            raise

        if previous_id is not None:
            refreshed_previous = self.revisions.get_by_id(org_id, previous_id)
            if (
                refreshed_previous is None
                or refreshed_previous.payload != previous_payload
                or refreshed_previous.payload_checksum != previous_checksum
            ):
                raise RuntimeError("previous revision mutated unexpectedly")

        return site, content_type, locked_entry, revision

    def _assert_media_refs(
        self, org_id: str, site_id: uuid.UUID, payload: dict[str, Any]
    ) -> None:
        refs: list[dict[str, Any]] = []
        hero = payload.get("hero")
        if isinstance(hero, dict) and isinstance(hero.get("media"), dict):
            refs.extend(hero["media"].values())
        media = payload.get("media")
        if isinstance(media, dict):
            refs.append(media)
        gallery = payload.get("gallery")
        if isinstance(gallery, list):
            refs.extend(item for item in gallery if isinstance(item, dict))
        for ref in refs:
            asset_id = uuid.UUID(ref["asset_id"])
            version_id = uuid.UUID(ref["version_id"])
            variant = self.db.scalar(
                select(MediaVariant)
                .join(
                    MediaVersion,
                    (MediaVersion.org_id == MediaVariant.org_id)
                    & (MediaVersion.site_id == MediaVariant.site_id)
                    & (MediaVersion.id == MediaVariant.version_id),
                )
                .join(
                    MediaAsset,
                    (MediaAsset.org_id == MediaVersion.org_id)
                    & (MediaAsset.site_id == MediaVersion.site_id)
                    & (MediaAsset.id == MediaVersion.asset_id),
                )
                .where(
                    MediaVariant.org_id == org_id,
                    MediaVariant.site_id == site_id,
                    MediaVariant.version_id == version_id,
                    MediaVariant.name == ref["variant"],
                    MediaVersion.asset_id == asset_id,
                    MediaAsset.archived_at.is_(None),
                )
            )
            if variant is None:
                raise ServiceError(
                    422, "media_reference_not_ready",
                    "Referenced media version and variant must be ready for this site",
                )

    def list_audit(self, org_id: str, site_key: str, *, limit: int = 50):
        site = self._require_site(org_id, site_key)
        return self.audit.list_for_site(org_id, site.id, limit=limit)

    def get_hub_integration(self, org_id: str, site_key: str) -> dict[str, Any]:
        site = self._require_site(org_id, site_key)
        hub_url = self.settings.hub_public_url.strip().rstrip("/") or "https://hub.worldcashbox.ru"
        deep_link = f"{hub_url}/posts"
        secret_ok = len(self.settings.article_sync_secret.strip()) >= 32
        scope_ok = (
            self.settings.article_sync_org_id.strip() == org_id
            and self.settings.article_sync_site_key.strip() == site_key
        )
        status = "connected" if secret_ok and scope_ok else "not_configured"
        last_success_at = None
        if status == "connected":
            event = self.audit.latest_for_site_action(
                org_id,
                site.id,
                action="article.upsert",
                actor_sub=MACHINE_ARTICLE_SUB,
                result="success",
            )
            if event is not None:
                last_success_at = event.created_at
        return {
            "status": status,
            "site_key": site_key,
            "hub_url": hub_url,
            "deep_link": deep_link,
            "last_success_at": last_success_at,
        }

    def list_releases(
        self, org_id: str, site_key: str, *, stream: str = RELEASE_STREAM_CONTENT, limit: int = 50
    ):
        site = self._require_release_site(org_id, site_key, stream=stream)
        releases = self.releases.list_for_site_env(
            org_id, site.id, RELEASE_ENVIRONMENT_PRODUCTION, stream=stream, limit=limit
        )
        results: list[tuple[Release, list[ReleaseItem]]] = []
        for release in releases:
            items = self.release_items.list_for_release(org_id, release.id)
            if not items and stream != RELEASE_STREAM_BLOG:
                raise RuntimeError(f"release {release.id} is missing release_items")
            results.append((release, items))
        return results

    def get_deployment(
        self, org_id: str, site_key: str, *, stream: str = RELEASE_STREAM_CONTENT
    ):
        site = self._require_release_site(org_id, site_key, stream=stream)
        environment = RELEASE_ENVIRONMENT_PRODUCTION
        desired = self.releases.get_latest(org_id, site.id, environment, stream=stream)
        observed = self.observed.get(org_id, site.id, environment, stream=stream)
        sync_state = self._deployment_sync_state(desired, observed)
        return site, environment, desired, observed, sync_state

    def create_page_home_release(
        self,
        *,
        org_id: str,
        site_key: str,
        actor_sub: str,
        revision_id: uuid.UUID,
        expected_observed_release_id: uuid.UUID | None,
        request_id: str,
    ) -> tuple[Release, list[ReleaseItem]]:
        self._require_release_site(org_id, site_key)
        site, content_type, entry = self._resolve_entry(
            org_id,
            site_key,
            PAGE_HOME_CONTENT_TYPE,
            PAGE_HOME_SCHEMA_VERSION,
            PAGE_HOME_ENTRY_KEY,
            "page.home",
        )
        revision = self.revisions.get_by_id(org_id, revision_id)
        if revision is None or revision.entry_id != entry.id:
            raise ServiceError(404, "revision_not_found", "Revision not found")
        self._assert_revision_integrity(content_type.json_schema, revision)
        return self._create_release_transaction(
            org_id=org_id,
            site=site,
            resolved_items=[(content_type, entry, revision)],
            actor_sub=actor_sub,
            expected_observed_release_id=expected_observed_release_id,
            request_id=request_id,
            audit_action="release.create",
            rollback_of_id=None,
            snapshot_entries=None,
            snapshot_assets=None,
            require_current_revisions=False,
        )

    def create_bundle_release(
        self,
        *,
        org_id: str,
        site_key: str,
        actor_sub: str,
        home_revision_id: uuid.UUID,
        promotion_revision_ids: list[uuid.UUID],
        expected_observed_release_id: uuid.UUID | None,
        request_id: str,
    ) -> tuple[Release, list[ReleaseItem]]:
        site = self._require_release_site(org_id, site_key)
        if len(set(promotion_revision_ids)) != len(promotion_revision_ids):
            raise ServiceError(
                422, "release_bundle_duplicate_revision",
                "Promotion revision ids must be unique",
            )
        home_type = self.content_types.get(
            org_id, site.id, PAGE_HOME_CONTENT_TYPE, PAGE_HOME_V2_SCHEMA_VERSION
        )
        if home_type is None:
            raise ServiceError(404, "content_type_not_found", "page.home@2 is not configured")
        home_entry = self.entries.get_by_key(
            org_id, site.id, home_type.id, PAGE_HOME_ENTRY_KEY
        )
        if home_entry is None:
            raise ServiceError(404, "entry_not_found", "page.home@2 entry not found")
        resolved = [
            self._resolve_current_release_revision(
                org_id, site.id, home_type, home_entry, home_revision_id
            )
        ]
        promotion_type = self.content_types.get(
            org_id, site.id, PROMOTION_CONTENT_TYPE, PROMOTION_SCHEMA_VERSION
        )
        if promotion_type is None:
            raise ServiceError(404, "content_type_not_found", "promotion@1 is not configured")
        for revision_id in promotion_revision_ids:
            revision = self.revisions.get_by_id(org_id, revision_id)
            if revision is None:
                raise ServiceError(404, "revision_not_found", "Revision not found")
            entry = self.entries.get_by_id(org_id, revision.entry_id)
            if (
                entry is None
                or entry.site_id != site.id
                or entry.content_type_id != promotion_type.id
                or entry.archived_at is not None
            ):
                raise ServiceError(404, "revision_not_found", "Revision not found")
            resolved.append(
                self._resolve_current_release_revision(
                    org_id, site.id, promotion_type, entry, revision_id
                )
            )
        assets = self._release_assets(org_id, site.id, resolved)
        return self._create_release_transaction(
            org_id=org_id,
            site=site,
            resolved_items=resolved,
            actor_sub=actor_sub,
            expected_observed_release_id=expected_observed_release_id,
            request_id=request_id,
            audit_action="release.create",
            rollback_of_id=None,
            snapshot_entries=None,
            snapshot_assets=assets,
            require_current_revisions=True,
        )

    def create_catalog_release(
        self,
        *,
        org_id: str,
        site_key: str,
        actor_sub: str,
        expected_observed_release_id: uuid.UUID | None,
        request_id: str,
    ) -> tuple[Release, list[ReleaseItem]]:
        site = self._require_release_site(org_id, site_key, stream=RELEASE_STREAM_CATALOG)
        if self.sites.lock_by_id(org_id, site.id) is None:
            raise ServiceError(404, "site_not_found", f"Site '{site_key}' not found")
        taxonomy_type = self.content_types.get(
            org_id, site.id, CATALOG_TAXONOMY_CONTENT_TYPE, CATALOG_TAXONOMY_SCHEMA_VERSION
        )
        if taxonomy_type is None:
            raise ServiceError(
                404, "content_type_not_found", "catalog.taxonomy@1 is not configured"
            )
        taxonomy_entry = self.entries.get_by_key(
            org_id, site.id, taxonomy_type.id, CATALOG_TAXONOMY_ENTRY_KEY
        )
        if taxonomy_entry is None or taxonomy_entry.archived_at is not None:
            raise ServiceError(404, "entry_not_found", "catalog taxonomy entry not found")
        taxonomy_head = self.revisions.get_head(org_id, taxonomy_entry.id)
        if taxonomy_head is None:
            raise ServiceError(
                422, "catalog_taxonomy_required", "Catalog taxonomy revision is required"
            )
        taxonomy_pairs = self._taxonomy_category_pairs(taxonomy_head.payload)
        resolved: list[tuple[Any, Entry, Any]] = [
            self._resolve_current_release_revision(
                org_id, site.id, taxonomy_type, taxonomy_entry, taxonomy_head.id
            )
        ]
        product_type = self.content_types.get(
            org_id, site.id, PRODUCT_CONTENT_TYPE, PRODUCT_SCHEMA_VERSION
        )
        if product_type is None:
            raise ServiceError(404, "content_type_not_found", "product@1 is not configured")
        product_entries = list(
            self.db.scalars(
                select(Entry)
                .where(
                    Entry.org_id == org_id,
                    Entry.site_id == site.id,
                    Entry.content_type_id == product_type.id,
                    Entry.archived_at.is_(None),
                )
                .order_by(Entry.website_position.nulls_last(), Entry.entry_key)
            ).all()
        )
        product_ids: set[str] = set()
        taxonomy_mismatches: list[dict[str, Any]] = []
        product_heads: list[tuple[Entry, Any]] = []
        for entry in product_entries:
            if not entry.website_visible:
                continue
            head = self.revisions.get_head(org_id, entry.id)
            if head is None:
                raise ServiceError(
                    422,
                    "catalog_product_revision_required",
                    f"Product entry {entry.entry_key} has no revision",
                )
            payload_id = head.payload.get("id")
            expected_key = f"product:{payload_id}"
            if entry.entry_key != expected_key:
                raise ServiceError(
                    422,
                    "catalog_product_key_mismatch",
                    "Product entry_key must match payload.id",
                )
            if not isinstance(payload_id, str) or payload_id in product_ids:
                raise ServiceError(
                    422, "catalog_product_duplicate", "Catalog products must have unique ids"
                )
            product_ids.add(payload_id)
            category = head.payload.get("category")
            subcategory = head.payload.get("subcategory")
            if not isinstance(category, str) or (category, subcategory) not in taxonomy_pairs:
                taxonomy_mismatches.append(
                    {
                        "product_id": payload_id,
                        "product_name": head.payload.get("name"),
                        "category": category,
                        "subcategory": subcategory,
                    }
                )
            product_heads.append((entry, head))
        if taxonomy_mismatches:
            raise ServiceError(
                422,
                "catalog_taxonomy_mismatch",
                "Some products refer to a category or subcategory missing from the current taxonomy",
                details={
                    "count": len(taxonomy_mismatches),
                    "products": taxonomy_mismatches[:20],
                },
            )
        for entry, head in product_heads:
            resolved.append(
                self._resolve_current_release_revision(
                    org_id, site.id, product_type, entry, head.id
                )
            )
        assets = self._release_assets(org_id, site.id, resolved)
        return self._create_release_transaction(
            org_id=org_id,
            site=site,
            resolved_items=resolved,
            actor_sub=actor_sub,
            expected_observed_release_id=expected_observed_release_id,
            request_id=request_id,
            audit_action="release.create",
            rollback_of_id=None,
            snapshot_entries=None,
            snapshot_assets=assets,
            require_current_revisions=True,
            stream=RELEASE_STREAM_CATALOG,
            renderer_contract=RENDERER_CONTRACT_CATALOG,
        )

    def _taxonomy_category_pairs(self, payload: dict[str, Any]) -> set[tuple[str, str | None]]:
        pairs: set[tuple[str, str | None]] = set()
        categories = payload.get("categories")
        if not isinstance(categories, list):
            return pairs
        for category in categories:
            if not isinstance(category, dict):
                continue
            category_id = category.get("id")
            if not isinstance(category_id, str):
                continue
            pairs.add((category_id, None))
            subs = category.get("subcategories")
            if not isinstance(subs, list):
                continue
            for sub in subs:
                if not isinstance(sub, dict):
                    continue
                sub_id = sub.get("id")
                if isinstance(sub_id, str):
                    pairs.add((category_id, sub_id))
        return pairs

    def rollback_release(
        self,
        *,
        org_id: str,
        site_key: str,
        actor_sub: str,
        target_release_id: uuid.UUID,
        expected_observed_release_id: uuid.UUID | None,
        request_id: str,
    ) -> tuple[Release, list[ReleaseItem]]:
        site = self._require_release_site(org_id, site_key, stream=RELEASE_STREAM_CATALOG)
        target = self.releases.get_by_id(org_id, site.id, target_release_id)
        if (
            target is None
            or (site_key == "evobox" and target.stream != RELEASE_STREAM_CATALOG)
            or target.environment != RELEASE_ENVIRONMENT_PRODUCTION
            or target.status != "succeeded"
        ):
            raise ServiceError(404, "release_not_found", "Release not found")

        target_items = self.release_items.list_for_release(org_id, target.id)
        if not target_items:
            raise ServiceError(404, "release_not_found", "Release not found")
        resolved_items, snapshot_entries, snapshot_assets = (
            self._assert_rollback_target_snapshot(
            org_id=org_id,
            site=site,
            target=target,
            target_items=target_items,
        ))

        return self._create_release_transaction(
            org_id=org_id,
            site=site,
            resolved_items=resolved_items,
            actor_sub=actor_sub,
            expected_observed_release_id=expected_observed_release_id,
            request_id=request_id,
            audit_action="release.rollback",
            rollback_of_id=target.id,
            snapshot_entries=snapshot_entries,
            snapshot_assets=snapshot_assets,
            require_current_revisions=False,
            stream=getattr(target, "stream", RELEASE_STREAM_CONTENT) or RELEASE_STREAM_CONTENT,
            renderer_contract=target.snapshot.get("renderer_contract")
            if isinstance(target.snapshot, dict)
            else None,
        )

    def retry_release(
        self,
        *,
        org_id: str,
        site_key: str,
        actor_sub: str,
        release_id: uuid.UUID,
        request_id: str,
    ) -> tuple[Release, list[ReleaseItem]]:
        site = self._require_release_site(org_id, site_key, stream=RELEASE_STREAM_CATALOG)

        # Lock order must match the worker: active outbox event(s) -> release.
        active_events = list(
            self.db.scalars(
                select(OutboxEvent)
                .where(
                    OutboxEvent.org_id == org_id,
                    OutboxEvent.aggregate_id == release_id,
                    OutboxEvent.topic == OUTBOX_TOPIC_RELEASE_DELIVER,
                    OutboxEvent.status.in_(("pending", "claimed")),
                )
                .order_by(OutboxEvent.id.asc())
                .with_for_update()
            ).all()
        )

        release = self.db.scalars(
            select(Release)
            .where(
                Release.org_id == org_id,
                Release.site_id == site.id,
                Release.id == release_id,
            )
            .with_for_update()
        ).first()
        if (release is None or release.environment != RELEASE_ENVIRONMENT_PRODUCTION
                or (site_key == "evobox" and release.stream != RELEASE_STREAM_CATALOG)):
            raise ServiceError(404, "release_not_found", "Release not found")
        if release.status not in {"failed", "unknown"}:
            raise ServiceError(
                409,
                "release_retry_not_allowed",
                "Release cannot be retried in its current state",
            )

        items = self.release_items.list_for_release(org_id, release.id)
        if not items:
            raise ServiceError(404, "release_not_found", "Release not found")
        item = items[0]

        now = datetime.now(timezone.utc)
        for event in active_events:
            if event.status == "claimed":
                delivering = list(
                    self.db.scalars(
                        select(DeliveryAttempt)
                        .where(
                            DeliveryAttempt.outbox_event_id == event.id,
                            DeliveryAttempt.status == "delivering",
                        )
                        .with_for_update()
                    ).all()
                )
                for attempt in delivering:
                    attempt.status = "unknown"
                    attempt.error_code = "manual_retry_superseded"
                    attempt.finished_at = now
            event.status = "superseded"
            event.completed_at = now
            event.claimed_at = None
            event.lease_expires_at = None

        generation = count_outbox_generations(self.db, org_id, release.id) + 1
        delivery_key = release_delivery_key(release.id, generation)
        requires_reconcile = release.status == "unknown"
        try:
            release.status = "queued"
            release.observed_at = None
            self.outbox.create(
                org_id=org_id,
                topic=OUTBOX_TOPIC_RELEASE_DELIVER,
                aggregate_id=release.id,
                delivery_key=delivery_key,
                payload={
                    "release_id": str(release.id),
                    "site_key": site.site_key,
                    "environment": release.environment,
                    "manifest_checksum": release.manifest_checksum,
                    "generation": generation,
                    "requires_reconcile": requires_reconcile,
                },
            )
            self.audit.create(
                org_id=org_id,
                site_id=site.id,
                actor_sub=actor_sub,
                action="release.retry",
                entity_type="release",
                entity_id=str(release.id),
                result="success",
                request_id=request_id,
                metadata={
                    "revision_id": str(item.revision_id),
                    "release_number": release.number,
                    "manifest_checksum": release.manifest_checksum,
                    "generation": generation,
                },
            )
            self.db.commit()
            self.db.refresh(release)
            self.db.refresh(item)
        except IntegrityError:
            self.db.rollback()
            raise ServiceError(
                409,
                "release_retry_conflict",
                "Concurrent retry conflicted",
            ) from None
        except Exception:
            self.db.rollback()
            raise
        return release, items

    def _create_release_transaction(
        self,
        *,
        org_id: str,
        site,
        resolved_items: list[tuple[Any, Entry, Any]],
        actor_sub: str,
        expected_observed_release_id: uuid.UUID | None,
        request_id: str,
        audit_action: str,
        rollback_of_id: uuid.UUID | None,
        snapshot_entries: list[dict[str, Any]] | None,
        snapshot_assets: list[dict[str, Any]] | None,
        require_current_revisions: bool,
        stream: str = RELEASE_STREAM_CONTENT,
        renderer_contract: str | None = None,
    ) -> tuple[Release, list[ReleaseItem]]:
        environment = RELEASE_ENVIRONMENT_PRODUCTION
        locked_site = self.sites.lock_by_id(org_id, site.id)
        if locked_site is None:
            raise ServiceError(404, "site_not_found", f"Site '{site.site_key}' not found")
        if require_current_revisions:
            for _, entry, revision in resolved_items:
                locked_entry = self.entries.lock_by_id(org_id, entry.id)
                head = self.revisions.get_head(org_id, entry.id)
                if (
                    locked_entry is None
                    or locked_entry.site_id != site.id
                    or locked_entry.archived_at is not None
                    or head is None
                    or head.id != revision.id
                ):
                    raise ServiceError(
                        409, "release_revision_not_current",
                        "Every bundle revision must remain current while creating the release",
                    )

        observed = self.observed.get(org_id, site.id, environment, stream=stream)
        self._assert_observed_expectation(expected_observed_release_id, observed)

        release_id = uuid.uuid4()
        number = self.releases.next_number(org_id, site.id, environment, stream=stream)
        created_at = datetime.now(timezone.utc)
        created_at_iso = created_at.isoformat().replace("+00:00", "Z")

        if snapshot_entries is None:
            entries_payload = [
                {
                    "content_type": content_type.key,
                    "entry_key": entry.entry_key,
                    "schema_version": content_type.schema_version,
                    "revision_id": str(revision.id),
                    "payload_checksum": revision.payload_checksum,
                    "payload": revision.payload,
                }
                for content_type, entry, revision in resolved_items
            ]
        else:
            entries_payload = copy.deepcopy(snapshot_entries)

        if renderer_contract is None:
            renderer_contract = (
                RENDERER_CONTRACT_V1
                if len(resolved_items) == 1
                and resolved_items[0][0].key == PAGE_HOME_CONTENT_TYPE
                and resolved_items[0][0].schema_version == PAGE_HOME_SCHEMA_VERSION
                else RENDERER_CONTRACT_V2
            )
        envelope = {
            "release_id": str(release_id),
            "org_id": org_id,
            "site_key": site.site_key,
            "environment": environment,
            "release_number": number,
            "renderer_contract": renderer_contract,
            "entries": entries_payload,
            "assets": copy.deepcopy(snapshot_assets or []),
            "created_at": created_at_iso,
        }
        manifest_checksum = payload_checksum(envelope)
        snapshot = {**envelope, "manifest_checksum": manifest_checksum}
        max_bytes = (
            self.settings.release_catalog_snapshot_max_bytes
            if stream == RELEASE_STREAM_CATALOG
            else self.settings.release_blog_snapshot_max_bytes
            if stream == RELEASE_STREAM_BLOG
            else self.settings.release_snapshot_max_bytes
        )
        if len(canonical_json_bytes(snapshot)) > max_bytes:
            raise ServiceError(
                422, "release_snapshot_too_large",
                "Release snapshot exceeds the configured size limit",
            )

        try:
            release = self.releases.create(
                release_id=release_id,
                org_id=org_id,
                site_id=site.id,
                environment=environment,
                number=number,
                status="queued",
                snapshot=snapshot,
                manifest_checksum=manifest_checksum,
                rollback_of_id=rollback_of_id,
                created_by=actor_sub,
                stream=stream,
            )
            items = [
                self.release_items.create(
                    org_id=org_id,
                    site_id=site.id,
                    release_id=release.id,
                    entry_id=entry.id,
                    revision_id=revision.id,
                )
                for _, entry, revision in resolved_items
            ]
            delivery_key = release_delivery_key(release.id, 1)
            self.outbox.create(
                org_id=org_id,
                topic=OUTBOX_TOPIC_RELEASE_DELIVER,
                aggregate_id=release.id,
                delivery_key=delivery_key,
                payload={
                    "release_id": str(release.id),
                    "site_key": site.site_key,
                    "environment": environment,
                    "stream": stream,
                    "manifest_checksum": manifest_checksum,
                    "generation": 1,
                },
            )
            audit_metadata: dict[str, Any] = {
                "revision_ids": [str(item[2].id) for item in resolved_items],
                "release_number": number,
                "manifest_checksum": manifest_checksum,
                "stream": stream,
                "renderer_contract": renderer_contract,
            }
            if resolved_items:
                audit_metadata["revision_id"] = str(resolved_items[0][2].id)
            if rollback_of_id is not None:
                audit_metadata["rollback_of_id"] = str(rollback_of_id)
            self.audit.create(
                org_id=org_id,
                site_id=site.id,
                actor_sub=actor_sub,
                action=audit_action,
                entity_type="release",
                entity_id=str(release.id),
                result="success",
                request_id=request_id,
                metadata=audit_metadata,
            )
            self.db.commit()
            self.db.refresh(release)
            for item in items:
                self.db.refresh(item)
        except IntegrityError:
            self.db.rollback()
            raise ServiceError(
                409,
                "release_conflict",
                "Concurrent release creation conflicted",
            ) from None
        except Exception:
            self.db.rollback()
            raise
        return release, items

    def _assert_revision_integrity(self, json_schema: dict[str, Any], revision) -> None:
        if payload_checksum(revision.payload) != revision.payload_checksum:
            raise ServiceError(
                409,
                "revision_checksum_mismatch",
                "Revision integrity check failed",
            )
        if validate_payload(json_schema, revision.payload):
            raise ServiceError(
                409,
                "revision_schema_mismatch",
                "Revision no longer matches schema",
            )

    def _resolve_current_release_revision(
        self, org_id: str, site_id: uuid.UUID, content_type, entry: Entry,
        revision_id: uuid.UUID,
    ) -> tuple[Any, Entry, Any]:
        revision = self.revisions.get_by_id(org_id, revision_id)
        head = self.revisions.get_head(org_id, entry.id)
        if (
            revision is None
            or revision.entry_id != entry.id
            or entry.site_id != site_id
            or entry.archived_at is not None
            or head is None
            or head.id != revision.id
        ):
            raise ServiceError(
                409, "release_revision_not_current",
                "Every bundle revision must be the current revision of its entry",
            )
        self._assert_revision_integrity(content_type.json_schema, revision)
        return content_type, entry, revision

    def _release_assets(
        self, org_id: str, site_id: uuid.UUID,
        resolved_items: list[tuple[Any, Entry, Any]],
        *, allow_archived: bool = False,
    ) -> list[dict[str, Any]]:
        selected: dict[tuple[str, str, str], dict[str, Any]] = {}
        for _, _, revision in resolved_items:
            refs: list[dict[str, Any]] = []
            hero = revision.payload.get("hero")
            if isinstance(hero, dict) and isinstance(hero.get("media"), dict):
                refs.extend(hero["media"].values())
            if isinstance(revision.payload.get("media"), dict):
                refs.append(revision.payload["media"])
            gallery = revision.payload.get("gallery")
            if isinstance(gallery, list):
                refs.extend(item for item in gallery if isinstance(item, dict))
            for ref in refs:
                try:
                    asset_id = uuid.UUID(ref["asset_id"])
                    version_id = uuid.UUID(ref["version_id"])
                    variant_name = ref["variant"]
                except (KeyError, TypeError, ValueError):
                    raise ServiceError(
                        422, "media_reference_not_ready",
                        "Release contains an invalid media reference",
                    ) from None
                stmt = (
                    select(MediaVariant, MediaVersion, MediaAsset)
                    .join(
                        MediaVersion,
                        (MediaVersion.org_id == MediaVariant.org_id)
                        & (MediaVersion.site_id == MediaVariant.site_id)
                        & (MediaVersion.id == MediaVariant.version_id),
                    )
                    .join(
                        MediaAsset,
                        (MediaAsset.org_id == MediaVersion.org_id)
                        & (MediaAsset.site_id == MediaVersion.site_id)
                        & (MediaAsset.id == MediaVersion.asset_id),
                    )
                    .where(
                        MediaVariant.org_id == org_id,
                        MediaVariant.site_id == site_id,
                        MediaVariant.version_id == version_id,
                        MediaVariant.name == variant_name,
                        MediaVersion.asset_id == asset_id,
                    )
                )
                if not allow_archived:
                    stmt = stmt.where(MediaAsset.archived_at.is_(None))
                row = self.db.execute(stmt).first()
                if row is None or not self.settings.media_public_base_url.strip():
                    raise ServiceError(
                        422, "media_reference_not_ready",
                        "Every release media reference must resolve to an immutable variant",
                    )
                variant, version, _ = row
                key = (str(asset_id), str(version_id), variant.name)
                selected[key] = {
                    "asset_id": str(asset_id),
                    "version_id": str(version_id),
                    "variant": variant.name,
                    "media_type": variant.media_type,
                    "width": variant.width,
                    "height": variant.height,
                    "byte_size": variant.byte_size,
                    "sha256": variant.sha256,
                    "url": (
                        f"{self.settings.media_public_base_url.rstrip('/')}/"
                        f"{variant.object_key}"
                    ),
                }
        return [selected[key] for key in sorted(selected)]

    def _assert_rollback_target_snapshot(
        self,
        *,
        org_id: str,
        site,
        target: Release,
        target_items: list[ReleaseItem],
    ) -> tuple[
        list[tuple[Any, Entry, Any]], list[dict[str, Any]], list[dict[str, Any]]
    ]:
        snapshot = target.snapshot
        if not isinstance(snapshot, dict):
            raise ServiceError(
                409, "release_snapshot_invalid", "Target snapshot is invalid"
            )

        without_checksum = {
            key: value for key, value in snapshot.items() if key != "manifest_checksum"
        }
        recomputed = payload_checksum(without_checksum)
        embedded = snapshot.get("manifest_checksum")
        if (
            recomputed != target.manifest_checksum
            or embedded != target.manifest_checksum
            or recomputed != embedded
        ):
            raise ServiceError(
                409, "release_snapshot_invalid", "Target snapshot is invalid"
            )

        entries = snapshot.get("entries")
        assets = snapshot.get("assets")
        if (
            snapshot.get("org_id") != org_id
            or snapshot.get("site_key") != site.site_key
            or snapshot.get("environment") != RELEASE_ENVIRONMENT_PRODUCTION
            or snapshot.get("renderer_contract")
            not in {
                RENDERER_CONTRACT_V1,
                RENDERER_CONTRACT_V2,
                RENDERER_CONTRACT_CATALOG,
                RENDERER_CONTRACT_BLOG,
            }
            or not isinstance(entries, list)
            or not entries
            or not isinstance(assets, list)
            or len(entries) != len(target_items)
        ):
            raise ServiceError(
                409, "release_snapshot_invalid", "Target snapshot is invalid"
            )

        item_by_revision = {str(item.revision_id): item for item in target_items}
        resolved: list[tuple[Any, Entry, Any]] = []
        contract = snapshot.get("renderer_contract")
        for index, entry_payload in enumerate(entries):
            if not isinstance(entry_payload, dict):
                raise ServiceError(409, "release_snapshot_invalid", "Target snapshot is invalid")
            content_key = entry_payload.get("content_type")
            schema_version = entry_payload.get("schema_version")
            if contract == RENDERER_CONTRACT_CATALOG:
                valid_position = (
                    index == 0
                    and content_key == CATALOG_TAXONOMY_CONTENT_TYPE
                    and schema_version == CATALOG_TAXONOMY_SCHEMA_VERSION
                ) or (
                    index > 0
                    and content_key == PRODUCT_CONTENT_TYPE
                    and schema_version == PRODUCT_SCHEMA_VERSION
                )
            elif contract == RENDERER_CONTRACT_BLOG:
                valid_position = (
                    content_key == ARTICLE_CONTENT_TYPE
                    and schema_version == ARTICLE_SCHEMA_VERSION
                )
            else:
                valid_position = (
                    index == 0
                    and content_key == PAGE_HOME_CONTENT_TYPE
                    and schema_version in {PAGE_HOME_SCHEMA_VERSION, PAGE_HOME_V2_SCHEMA_VERSION}
                ) or (
                    index > 0
                    and content_key == PROMOTION_CONTENT_TYPE
                    and schema_version == PROMOTION_SCHEMA_VERSION
                )
            if not valid_position:
                raise ServiceError(409, "release_snapshot_invalid", "Target snapshot is invalid")
            revision_id = entry_payload.get("revision_id")
            item = item_by_revision.get(revision_id)
            content_type = self.content_types.get(
                org_id, site.id, content_key, schema_version
            )
            entry = self.entries.get_by_id(org_id, item.entry_id) if item else None
            revision = self.revisions.get_by_id(org_id, item.revision_id) if item else None
            payload = entry_payload.get("payload")
            expected_checksum = payload_checksum(payload) if isinstance(payload, dict) else None
            if (
                item is None
                or content_type is None
                or entry is None
                or revision is None
                or entry.site_id != site.id
                or entry.content_type_id != content_type.id
                or revision.entry_id != entry.id
                or entry_payload.get("entry_key") != entry.entry_key
                or entry_payload.get("payload_checksum") != expected_checksum
                or revision.payload != payload
                or revision.payload_checksum != expected_checksum
                or payload_checksum(revision.payload) != revision.payload_checksum
                or validate_payload(content_type.json_schema, payload)
            ):
                raise ServiceError(409, "release_snapshot_invalid", "Target snapshot is invalid")
            resolved.append((content_type, entry, revision))
        if len({str(item[2].id) for item in resolved}) != len(resolved):
            raise ServiceError(409, "release_snapshot_invalid", "Target snapshot is invalid")
        if contract == RENDERER_CONTRACT_V1:
            if len(resolved) != 1 or resolved[0][0].schema_version != PAGE_HOME_SCHEMA_VERSION or assets:
                raise ServiceError(409, "release_snapshot_invalid", "Target snapshot is invalid")
        elif contract == RENDERER_CONTRACT_CATALOG:
            if (
                not resolved
                or resolved[0][0].key != CATALOG_TAXONOMY_CONTENT_TYPE
                or any(item[0].key != PRODUCT_CONTENT_TYPE for item in resolved[1:])
            ):
                raise ServiceError(409, "release_snapshot_invalid", "Target snapshot is invalid")
        elif contract == RENDERER_CONTRACT_BLOG:
            if not resolved or any(item[0].key != ARTICLE_CONTENT_TYPE for item in resolved):
                raise ServiceError(409, "release_snapshot_invalid", "Target snapshot is invalid")
            if assets:
                raise ServiceError(409, "release_snapshot_invalid", "Target snapshot is invalid")
        elif resolved[0][0].schema_version != PAGE_HOME_V2_SCHEMA_VERSION:
            raise ServiceError(409, "release_snapshot_invalid", "Target snapshot is invalid")
        expected_assets = self._release_assets(
            org_id, site.id, resolved, allow_archived=True
        )
        if assets != expected_assets:
            raise ServiceError(409, "release_snapshot_invalid", "Target snapshot is invalid")
        return resolved, copy.deepcopy(entries), copy.deepcopy(assets)

    def _assert_observed_expectation(
        self,
        expected_observed_release_id: uuid.UUID | None,
        observed: ObservedDeployment | None,
    ) -> None:
        actual = observed.release_id if observed is not None else None
        if expected_observed_release_id != actual:
            raise ServiceError(
                409,
                "deployment_conflict",
                "Observed deployment does not match expectation",
                details={
                    "expected": (
                        str(expected_observed_release_id)
                        if expected_observed_release_id is not None
                        else None
                    ),
                    "actual": str(actual) if actual is not None else None,
                },
            )

    @staticmethod
    def _deployment_sync_state(
        desired: Release | None, observed: ObservedDeployment | None
    ) -> str:
        if desired is None:
            return "pending"
        if (
            observed is not None
            and observed.release_id == desired.id
            and observed.manifest_checksum == desired.manifest_checksum
        ):
            return "in_sync"
        if observed is None or desired.status in ("queued", "delivering", "unknown"):
            return "pending"
        return "drift"

    def _require_release_site(self, org_id: str, site_key: str, *, stream=RELEASE_STREAM_CONTENT):
        if org_id == "wcb" and site_key == "evobox" and stream == RELEASE_STREAM_CATALOG:
            site = self._require_site(org_id, site_key)
            if site.registry_id is not None:
                return site
        if org_id != "wcb" or site_key != "worldcashbox":
            raise ServiceError(404, "site_not_found", "Release target not configured")
        return self._require_site(org_id, site_key)

    def _require_site(self, org_id: str, site_key: str):
        site = self.sites.get_by_key(org_id, site_key)
        if site is None:
            raise ServiceError(404, "site_not_found", f"Site '{site_key}' not found")
        return site

    def _resolve_entry(
        self, org_id: str, site_key: str, content_type_key: str,
        schema_version: int, entry_key: str, label: str,
    ):
        site = self._require_site(org_id, site_key)
        content_type = self.content_types.get(
            org_id, site.id, content_type_key, schema_version
        )
        if content_type is None:
            raise ServiceError(
                404,
                "content_type_not_found",
                f"{label}@{schema_version} is not configured for this site",
            )
        entry = self.entries.get_by_key(
            org_id, site.id, content_type.id, entry_key
        )
        if entry is None:
            raise ServiceError(
                404,
                "entry_not_found",
                f"{label} entry not found",
            )
        return site, content_type, entry
