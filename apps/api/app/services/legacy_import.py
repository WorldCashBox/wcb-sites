from __future__ import annotations

import copy
import hashlib
import json
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.checksum import payload_checksum
from app.integrations.media_storage import MediaStorage
from app.models import ContentType, Entry, MediaAsset, MediaVariant, MediaVersion, Revision, SiteRef
from app.security import validate_payload
from app.seed import PAGE_HOME_DEFAULT_PAYLOAD
from app.services.media import ALLOWED_IMAGE_TYPES, MediaService
from app.services.product_normalize import normalize_product_payload_for_schema


class LegacyImportError(RuntimeError):
    pass


# Deterministic 1x1 PNG used when a promotion banner file is missing and the
# operator opts into placeholder media. Shared across all such promotions.
PLACEHOLDER_RELATIVE = "wcb-import/placeholders/missing-banner.png"
PLACEHOLDER_PNG = bytes.fromhex(
    "89504e470d0a1a0a0000000d4948445200000001000000010802000000907753de"
    "0000000c49444154789c633871e2040004b40259162e81400000000049454e44ae426082"
)
PLACEHOLDER_SHA256 = hashlib.sha256(PLACEHOLDER_PNG).hexdigest()


@dataclass(frozen=True)
class SourceFile:
    relative_path: str
    absolute_path: Path | None
    body: bytes
    sha256: str
    synthetic: bool = False


class LegacySiteImporter:
    """Read-only legacy checkout importer with deterministic database identities."""

    def __init__(self, db: Session, storage: MediaStorage) -> None:
        self.db = db
        self.storage = storage

    def run(
        self, *, org_id: str, site_key: str, source_root: Path,
        hero_left: str, hero_right: str, actor_sub: str,
        dry_run: bool = False, expected_inventory: dict[str, str] | None = None,
        placeholder_missing_media: bool = False,
        # Deprecated alias kept for one release of operator scripts.
        omit_missing_promotions: bool = False,
    ) -> dict[str, Any]:
        use_placeholder = placeholder_missing_media or omit_missing_promotions
        root = source_root.resolve(strict=True)
        promotions_source = self._read_source(root, "data/promotions.json")
        try:
            decoded = json.loads(promotions_source.body)
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise LegacyImportError("data/promotions.json is not valid UTF-8 JSON") from exc
        promotions = decoded.get("promotions") if isinstance(decoded, dict) else decoded
        if not isinstance(promotions, list):
            raise LegacyImportError("data/promotions.json must contain an array")

        # Hero images remain hard-required. Missing promotion banners may use a
        # shared placeholder media asset only when explicitly enabled.
        for path in (hero_left, hero_right):
            self._read_source(root, path)
        placeholder_promotions: list[dict[str, Any]] = []
        selected: list[dict[str, Any]] = []
        # Maps normalised legacy image path -> SourceFile.relative_path used for media.
        media_key_by_image: dict[str, str] = {}
        image_paths = [hero_left, hero_right]
        needs_placeholder = False
        for item in promotions:
            if not isinstance(item, dict) or not isinstance(item.get("image"), str):
                raise LegacyImportError("Every promotion must be an object with an image path")
            relative = self._normalise_relative(item["image"])
            absolute = root / relative
            if absolute.is_file():
                selected.append(item)
                image_paths.append(item["image"])
                media_key_by_image[relative] = relative
                continue
            if not use_placeholder:
                raise LegacyImportError(f"Required source file is missing: {relative}")
            needs_placeholder = True
            selected.append(item)
            media_key_by_image[relative] = PLACEHOLDER_RELATIVE
            placeholder_promotions.append({
                "id": item.get("id"),
                "title": item.get("title"),
                "image": item["image"],
                "relative_path": relative,
                "reason": "missing_source_image_placeholder",
                "placeholder": PLACEHOLDER_RELATIVE,
            })

        sources = [promotions_source]
        by_path: dict[str, SourceFile] = {}
        for path in image_paths:
            source = self._read_source(root, path)
            by_path[source.relative_path] = source
        if needs_placeholder:
            by_path[PLACEHOLDER_RELATIVE] = SourceFile(
                relative_path=PLACEHOLDER_RELATIVE,
                absolute_path=None,
                body=PLACEHOLDER_PNG,
                sha256=PLACEHOLDER_SHA256,
                synthetic=True,
            )
        sources.extend(by_path[path] for path in sorted(by_path))
        inventory = {source.relative_path: source.sha256 for source in sources}
        if expected_inventory is not None and inventory != expected_inventory:
            raise LegacyImportError("Source inventory drifted from the expected SHA-256 inventory")

        site = self.db.scalar(select(SiteRef).where(
            SiteRef.org_id == org_id, SiteRef.site_key == site_key,
            SiteRef.active.is_(True),
        ))
        if site is None:
            raise LegacyImportError("Target site does not exist or is inactive")
        home_type = self._content_type(site, "page.home", 2)
        promotion_type = self._content_type(site, "promotion", 1)

        # Decode every image before any external or database write.
        decoded_media: dict[str, tuple[Any, str]] = {}
        for relative_path, source in by_path.items():
            image, media_type = MediaService._decode_image(source.body)
            if media_type not in ALLOWED_IMAGE_TYPES:
                raise LegacyImportError(f"Unsupported image type: {relative_path}")
            decoded_media[relative_path] = (image, media_type)

        report: dict[str, Any] = {
            "dry_run": dry_run,
            "org_id": org_id,
            "site_key": site_key,
            "source_root": str(root),
            "placeholder_missing_media": use_placeholder,
            "placeholder_promotions": placeholder_promotions,
            "inventory": [
                {"path": source.relative_path, "sha256": source.sha256, "byte_size": len(source.body)}
                for source in sources
            ],
            "media": {"created": 0, "reused": 0},
            "entries": {"created": 0, "unchanged": 0},
            "revisions": {"created": 0, "unchanged": 0},
        }
        self._validate_source_payloads(
            home_type, promotion_type, selected, hero_left, hero_right, by_path
        )
        if dry_run:
            refs = {
                path: self._dry_run_ref(site, source, report)
                for path, source in by_path.items()
            }
            home_payload = copy.deepcopy(PAGE_HOME_DEFAULT_PAYLOAD)
            home_payload["hero"]["media"] = {
                "left": {**refs[self._normalise_relative(hero_left)], "alt": "Кассовое оборудование"},
                "right": {**refs[self._normalise_relative(hero_right)], "alt": "POS-система"},
            }
            self._plan_entry(site, home_type, "route:/", home_payload, report)
            for index, source_payload in enumerate(selected):
                payload = dict(source_payload)
                payload["order"] = payload.get("order", index)
                image_key = self._normalise_relative(payload["image"])
                media_key = media_key_by_image[image_key]
                payload["media"] = {
                    **refs[media_key],
                    "alt": str(payload.get("title") or f"Promotion {payload.get('id')}"),
                }
                self._plan_entry(
                    site, promotion_type, f"promotion:{payload.get('id')}", payload, report
                )
            return report

        refs: dict[str, dict[str, str]] = {}
        for relative_path, source in by_path.items():
            refs[relative_path], created = self._import_media(
                site, source, decoded_media[relative_path], actor_sub
            )
            report["media"]["created" if created else "reused"] += 1

        home_payload = copy.deepcopy(PAGE_HOME_DEFAULT_PAYLOAD)
        home_payload["hero"]["media"] = {
            "left": {**refs[self._normalise_relative(hero_left)], "alt": "Кассовое оборудование"},
            "right": {**refs[self._normalise_relative(hero_right)], "alt": "POS-система"},
        }
        self._upsert_entry_revision(
            site, home_type, "route:/", home_payload, actor_sub, report
        )
        seen_ids: set[int] = set()
        for index, source_payload in enumerate(selected):
            legacy_id = source_payload.get("id")
            if not isinstance(legacy_id, int) or legacy_id < 1 or legacy_id in seen_ids:
                raise LegacyImportError("Promotion ids must be unique positive integers")
            seen_ids.add(legacy_id)
            payload = dict(source_payload)
            payload["order"] = payload.get("order", index)
            image_key = self._normalise_relative(payload["image"])
            media_key = media_key_by_image[image_key]
            payload["media"] = {
                **refs[media_key],
                "alt": str(payload.get("title") or f"Promotion {legacy_id}"),
            }
            self._upsert_entry_revision(
                site, promotion_type, f"promotion:{legacy_id}", payload, actor_sub, report
            )

        self._verify_inventory(sources)
        self.db.commit()
        return report

    def _dry_run_ref(
        self, site: SiteRef, source: SourceFile, report: dict[str, Any]
    ) -> dict[str, str]:
        existing = self.db.scalar(select(MediaVersion).where(
            MediaVersion.org_id == site.org_id,
            MediaVersion.site_id == site.id,
            MediaVersion.sha256 == source.sha256,
        ))
        if existing is not None:
            report["media"]["reused"] += 1
            return self._media_ref(existing.asset_id, existing.id)
        namespace = uuid.uuid5(uuid.NAMESPACE_URL, f"wcb-sites:{site.id}")
        report["media"]["created"] += 1
        return self._media_ref(
            uuid.uuid5(namespace, f"asset:{source.sha256}"),
            uuid.uuid5(namespace, f"version:{source.sha256}"),
        )

    def _plan_entry(
        self, site: SiteRef, content_type: ContentType, entry_key: str,
        payload: dict[str, Any], report: dict[str, Any],
    ) -> None:
        entry = self.db.scalar(select(Entry).where(
            Entry.org_id == site.org_id, Entry.site_id == site.id,
            Entry.content_type_id == content_type.id, Entry.entry_key == entry_key,
            Entry.archived_at.is_(None),
        ))
        if entry is None:
            report["entries"]["created"] += 1
            report["revisions"]["created"] += 1
            return
        report["entries"]["unchanged"] += 1
        head = self.db.scalar(select(Revision).where(
            Revision.org_id == site.org_id, Revision.entry_id == entry.id,
        ).order_by(Revision.number.desc()).limit(1))
        if head is None:
            report["revisions"]["created"] += 1
        elif head.payload == payload and head.payload_checksum == payload_checksum(payload):
            report["revisions"]["unchanged"] += 1
        else:
            raise LegacyImportError(f"Existing {entry_key} revision drifted from legacy source")

    def _import_media(
        self, site: SiteRef, source: SourceFile, decoded: tuple[Any, str], actor_sub: str
    ) -> tuple[dict[str, str], bool]:
        existing_row = self.db.execute(
            select(MediaVersion, MediaAsset)
            .join(
                MediaAsset,
                (MediaAsset.org_id == MediaVersion.org_id)
                & (MediaAsset.site_id == MediaVersion.site_id)
                & (MediaAsset.id == MediaVersion.asset_id),
            )
            .where(
                MediaVersion.org_id == site.org_id,
                MediaVersion.site_id == site.id,
                MediaVersion.sha256 == source.sha256,
            )
        ).first()
        if existing_row is not None:
            existing, asset = existing_row
            if asset.archived_at is not None:
                raise LegacyImportError("Existing checksum belongs to an archived media asset")
            variant = self.db.scalar(select(MediaVariant).where(
                MediaVariant.org_id == site.org_id,
                MediaVariant.site_id == site.id,
                MediaVariant.version_id == existing.id,
                MediaVariant.name == "lg",
            ))
            if variant is None:
                raise LegacyImportError("Existing checksum has no ready lg variant")
            return self._media_ref(existing.asset_id, existing.id), False

        namespace = uuid.uuid5(uuid.NAMESPACE_URL, f"wcb-sites:{site.id}")
        asset_id = uuid.uuid5(namespace, f"asset:{source.sha256}")
        version_id = uuid.uuid5(namespace, f"version:{source.sha256}")
        image, media_type = decoded
        original_key = f"originals/{site.id}/{source.sha256}"
        self.storage.put_private(key=original_key, body=source.body, media_type=media_type)
        asset = MediaAsset(
            id=asset_id, org_id=site.org_id, site_id=site.id,
            title=Path(source.relative_path).name, created_by=actor_sub,
        )
        version = MediaVersion(
            id=version_id, org_id=site.org_id, site_id=site.id, asset_id=asset_id,
            sha256=source.sha256, byte_size=len(source.body), media_type=media_type,
            width=image.width, height=image.height, original_key=original_key,
            created_by=actor_sub,
        )
        self.db.add_all([asset, version])
        self.db.flush()
        for name, body, width, height in MediaService._make_variants(image):
            digest = hashlib.sha256(body).hexdigest()
            key = f"variants/{site.id}/{source.sha256}/{name}-{digest}.webp"
            self.storage.put_public(key=key, body=body, media_type="image/webp")
            self.db.add(MediaVariant(
                id=uuid.uuid5(namespace, f"variant:{source.sha256}:{name}"),
                org_id=site.org_id, site_id=site.id, version_id=version_id, name=name,
                sha256=digest, byte_size=len(body), media_type="image/webp",
                width=width, height=height, object_key=key,
            ))
        self.db.flush()
        return self._media_ref(asset_id, version_id), True

    def _upsert_entry_revision(
        self, site: SiteRef, content_type: ContentType, entry_key: str,
        payload: dict[str, Any], actor_sub: str, report: dict[str, Any],
    ) -> None:
        errors = validate_payload(content_type.json_schema, payload)
        if errors:
            raise LegacyImportError(f"{entry_key} failed schema validation: {errors}")
        entry = self.db.scalar(select(Entry).where(
            Entry.org_id == site.org_id, Entry.site_id == site.id,
            Entry.content_type_id == content_type.id, Entry.entry_key == entry_key,
            Entry.archived_at.is_(None),
        ))
        if entry is None:
            entry = Entry(
                id=uuid.uuid5(content_type.id, entry_key), org_id=site.org_id,
                site_id=site.id, content_type_id=content_type.id, entry_key=entry_key,
            )
            self.db.add(entry)
            self.db.flush()
            report["entries"]["created"] += 1
        else:
            report["entries"]["unchanged"] += 1
        head = self.db.scalar(select(Revision).where(
            Revision.org_id == site.org_id, Revision.entry_id == entry.id,
        ).order_by(Revision.number.desc()).limit(1))
        checksum = payload_checksum(payload)
        if head is not None:
            if head.payload_checksum != checksum or head.payload != payload:
                raise LegacyImportError(f"Existing {entry_key} revision drifted from legacy source")
            report["revisions"]["unchanged"] += 1
            return
        self.db.add(Revision(
            id=uuid.uuid5(entry.id, checksum), org_id=site.org_id, entry_id=entry.id,
            number=1, payload=payload, payload_checksum=checksum,
            base_revision_id=None, created_by=actor_sub,
        ))
        report["revisions"]["created"] += 1

    def _validate_source_payloads(
        self, home_type: ContentType, promotion_type: ContentType,
        promotions: list[Any], hero_left: str, hero_right: str,
        sources: dict[str, SourceFile],
    ) -> None:
        placeholder = {
            "asset_id": str(uuid.uuid4()), "version_id": str(uuid.uuid4()),
            "variant": "lg", "alt": "Import validation",
        }
        home = copy.deepcopy(PAGE_HOME_DEFAULT_PAYLOAD)
        home["hero"]["media"] = {"left": placeholder, "right": placeholder}
        if validate_payload(home_type.json_schema, home):
            raise LegacyImportError("Generated page.home@2 payload is invalid")
        seen_ids: set[int] = set()
        for index, item in enumerate(promotions):
            if not isinstance(item, dict):
                raise LegacyImportError("Every promotion must be an object")
            legacy_id = item.get("id")
            if not isinstance(legacy_id, int) or legacy_id < 1 or legacy_id in seen_ids:
                raise LegacyImportError("Promotion ids must be unique positive integers")
            seen_ids.add(legacy_id)
            payload = {**item, "order": item.get("order", index), "media": placeholder}
            errors = validate_payload(promotion_type.json_schema, payload)
            if errors:
                raise LegacyImportError(f"promotion:{item.get('id')} failed schema validation: {errors}")
        # Resolve aliases now so missing hero paths fail in dry-run too.
        sources[self._normalise_relative(hero_left)]
        sources[self._normalise_relative(hero_right)]

    def _content_type(self, site: SiteRef, key: str, version: int) -> ContentType:
        value = self.db.scalar(select(ContentType).where(
            ContentType.org_id == site.org_id, ContentType.site_id == site.id,
            ContentType.key == key, ContentType.schema_version == version,
            ContentType.active.is_(True),
        ))
        if value is None:
            raise LegacyImportError(f"{key}@{version} is not configured for the target site")
        return value

    @staticmethod
    def _media_ref(asset_id: uuid.UUID, version_id: uuid.UUID) -> dict[str, str]:
        return {
            "asset_id": str(asset_id), "version_id": str(version_id),
            "variant": "lg",
        }

    @classmethod
    def _read_source(cls, root: Path, supplied_path: str) -> SourceFile:
        relative = cls._normalise_relative(supplied_path)
        try:
            path = (root / relative).resolve(strict=True)
        except (FileNotFoundError, OSError) as exc:
            raise LegacyImportError(f"Required source file is missing: {relative}") from exc
        if not path.is_file() or path != root and root not in path.parents:
            raise LegacyImportError(f"Source path escapes the legacy root: {supplied_path}")
        body = path.read_bytes()
        return SourceFile(relative, path, body, hashlib.sha256(body).hexdigest())

    @staticmethod
    def _normalise_relative(value: str) -> str:
        supplied = value.replace("\\", "/")
        normalised = (
            f"public/{supplied.lstrip('/')}"
            if supplied.startswith("/")
            else supplied
        )
        if not normalised:
            raise LegacyImportError("Source image path cannot be empty")
        return normalised

    @staticmethod
    def _verify_inventory(sources: list[SourceFile]) -> None:
        for source in sources:
            if source.synthetic or source.absolute_path is None:
                continue
            current = hashlib.sha256(source.absolute_path.read_bytes()).hexdigest()
            if current != source.sha256:
                raise LegacyImportError(f"Source file drifted during import: {source.relative_path}")

    def run_catalog(
        self,
        *,
        org_id: str,
        site_key: str,
        source_root: Path,
        actor_sub: str,
        dry_run: bool = False,
        expected_inventory: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        """Import taxonomy + products. Missing images → empty gallery (reported)."""
        root = source_root.resolve(strict=True)
        products_source = self._read_source(root, "data/products.json")
        categories_source = self._read_source(root, "data/categories.json")
        try:
            products_decoded = json.loads(products_source.body)
            categories_decoded = json.loads(categories_source.body)
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise LegacyImportError("Catalog JSON is not valid UTF-8 JSON") from exc

        products = (
            products_decoded
            if isinstance(products_decoded, list)
            else products_decoded.get("products")
            if isinstance(products_decoded, dict)
            else None
        )
        categories = (
            categories_decoded
            if isinstance(categories_decoded, list)
            else categories_decoded.get("categories")
            if isinstance(categories_decoded, dict)
            else None
        )
        if not isinstance(products, list):
            raise LegacyImportError("data/products.json must contain an array")
        if not isinstance(categories, list):
            raise LegacyImportError("data/categories.json must contain an array")

        taxonomy_payload = {"categories": categories}
        category_ids = {
            item["id"] for item in categories if isinstance(item, dict) and "id" in item
        }
        subcategory_ids: dict[str, set[str]] = {}
        subcategory_count = 0
        for item in categories:
            if not isinstance(item, dict):
                continue
            subs = item.get("subcategories") or []
            if not isinstance(subs, list):
                continue
            subcategory_count += len(subs)
            subcategory_ids[str(item.get("id"))] = {
                sub["id"] for sub in subs if isinstance(sub, dict) and "id" in sub
            }

        missing_images: list[dict[str, Any]] = []
        blocked: list[dict[str, Any]] = []
        accepted: list[dict[str, Any]] = []
        normalized: list[dict[str, Any]] = []
        image_paths: list[str] = []
        seen_product_ids: set[str] = set()
        image_sha_by_path: dict[str, str] = {}
        duplicate_images: list[str] = []

        for raw in products:
            if not isinstance(raw, dict):
                blocked.append({"reason": "not_object", "product": raw})
                continue
            product_id = raw.get("id")
            if not isinstance(product_id, str) or not product_id or product_id in seen_product_ids:
                blocked.append({"id": product_id, "reason": "invalid_or_duplicate_id"})
                continue
            seen_product_ids.add(product_id)
            category = raw.get("category")
            subcategory = raw.get("subcategory")
            if category not in category_ids:
                blocked.append({"id": product_id, "reason": "taxonomy_category_mismatch"})
                continue
            if subcategory is not None and subcategory not in subcategory_ids.get(str(category), set()):
                blocked.append({"id": product_id, "reason": "taxonomy_subcategory_mismatch"})
                continue

            payload = copy.deepcopy(raw)
            # Drop explicit nulls so optional schema fields stay omitted.
            payload = {key: value for key, value in payload.items() if value is not None}
            notes = normalize_product_payload_for_schema(payload)
            if notes:
                normalized.append({"id": product_id, "notes": notes})
            gallery: list[dict[str, str]] = []
            paths: list[str] = []
            if isinstance(payload.get("image"), str) and payload["image"].strip():
                paths.append(payload["image"])
            if isinstance(payload.get("images"), list):
                for item in payload["images"]:
                    if isinstance(item, str) and item.strip() and item not in paths:
                        paths.append(item)

            for path in paths:
                relative = self._normalise_relative(path)
                absolute = root / relative
                if not absolute.is_file():
                    missing_images.append({
                        "id": product_id,
                        "path": path,
                        "relative_path": relative,
                        "reason": "missing_source_image",
                    })
                    continue
                source = self._read_source(root, path)
                if relative in image_sha_by_path and image_sha_by_path[relative] != source.sha256:
                    duplicate_images.append(relative)
                image_sha_by_path[relative] = source.sha256
                image_paths.append(path)
                # Gallery filled after media import / dry-run refs.
                gallery.append({"_path": relative, "alt": str(payload.get("name") or product_id)})

            payload["gallery"] = gallery
            accepted.append(payload)

        sources = [products_source, categories_source]
        by_path: dict[str, SourceFile] = {}
        for path in image_paths:
            source = self._read_source(root, path)
            by_path[source.relative_path] = source
        sources.extend(by_path[path] for path in sorted(by_path))
        inventory = {source.relative_path: source.sha256 for source in sources}
        if expected_inventory is not None and inventory != expected_inventory:
            raise LegacyImportError("Source inventory drifted from the expected SHA-256 inventory")

        site = self.db.scalar(select(SiteRef).where(
            SiteRef.org_id == org_id, SiteRef.site_key == site_key,
            SiteRef.active.is_(True),
        ))
        if site is None:
            raise LegacyImportError("Target site does not exist or is inactive")
        taxonomy_type = self._content_type(site, "catalog.taxonomy", 1)
        product_type = self._content_type(site, "product", 1)

        if validate_payload(taxonomy_type.json_schema, taxonomy_payload):
            raise LegacyImportError("Generated catalog.taxonomy@1 payload is invalid")

        validated_products: list[dict[str, Any]] = []
        for payload in accepted:
            candidate = copy.deepcopy(payload)
            # Strip internal path markers before schema validation of media-less gallery.
            candidate["gallery"] = []
            errors = validate_payload(product_type.json_schema, candidate)
            if errors:
                blocked.append({
                    "id": payload.get("id"),
                    "reason": "schema_validation_failed",
                    "errors": errors,
                })
                continue
            validated_products.append(payload)

        report: dict[str, Any] = {
            "dry_run": dry_run,
            "org_id": org_id,
            "site_key": site_key,
            "source_root": str(root),
            "mode": "catalog",
            "counts": {
                "products_source": len(products),
                "products_accepted": len(validated_products),
                "products_blocked": len(blocked),
                "products_normalized": len(normalized),
                "categories": len(categories),
                "subcategories": subcategory_count,
                "missing_images": len(missing_images),
                "duplicate_image_paths": len(set(duplicate_images)),
            },
            "inventory": [
                {
                    "path": source.relative_path,
                    "sha256": source.sha256,
                    "byte_size": len(source.body),
                }
                for source in sources
            ],
            "missing_images": missing_images,
            "blocked": blocked,
            "normalized": normalized,
            "media": {"created": 0, "reused": 0},
            "entries": {"created": 0, "unchanged": 0},
            "revisions": {"created": 0, "unchanged": 0},
            "release_ready": len(blocked) == 0 and len(validated_products) > 0,
        }

        decoded_media: dict[str, tuple[Any, str]] = {}
        for relative_path, source in by_path.items():
            image, media_type = MediaService._decode_image(source.body)
            if media_type not in ALLOWED_IMAGE_TYPES:
                raise LegacyImportError(f"Unsupported image type: {relative_path}")
            decoded_media[relative_path] = (image, media_type)

        if dry_run:
            refs = {
                path: self._dry_run_ref(site, source, report)
                for path, source in by_path.items()
            }
            self._plan_entry(
                site, taxonomy_type, "catalog:taxonomy", taxonomy_payload, report
            )
            for payload in validated_products:
                product_payload = self._finalize_product_gallery(payload, refs)
                self._plan_entry(
                    site, product_type, f"product:{product_payload['id']}",
                    product_payload, report,
                )
            return report

        refs: dict[str, dict[str, str]] = {}
        for relative_path, source in by_path.items():
            refs[relative_path], created = self._import_media(
                site, source, decoded_media[relative_path], actor_sub
            )
            report["media"]["created" if created else "reused"] += 1

        self._upsert_entry_revision(
            site, taxonomy_type, "catalog:taxonomy", taxonomy_payload, actor_sub, report
        )
        for payload in validated_products:
            product_payload = self._finalize_product_gallery(payload, refs)
            self._upsert_entry_revision(
                site,
                product_type,
                f"product:{product_payload['id']}",
                product_payload,
                actor_sub,
                report,
            )

        self._verify_inventory(sources)
        self.db.commit()
        return report

    @staticmethod
    def _finalize_product_gallery(
        payload: dict[str, Any], refs: dict[str, dict[str, str]]
    ) -> dict[str, Any]:
        product = copy.deepcopy(payload)
        gallery: list[dict[str, str]] = []
        for item in product.get("gallery") or []:
            if not isinstance(item, dict):
                continue
            relative = item.get("_path")
            if not isinstance(relative, str) or relative not in refs:
                continue
            gallery.append({**refs[relative], "alt": str(item.get("alt") or product.get("id"))})
        product["gallery"] = gallery
        return product


def load_expected_inventory(path: Path) -> dict[str, str]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    rows = payload.get("inventory", payload)
    if isinstance(rows, list):
        return {row["path"]: row["sha256"] for row in rows}
    if isinstance(rows, dict):
        return {str(key): str(value) for key, value in rows.items()}
    raise LegacyImportError("Expected inventory must be an object or report inventory array")
