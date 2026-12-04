from __future__ import annotations

import hashlib
import io
import re
import uuid
from datetime import datetime, timedelta, timezone

from PIL import Image, ImageOps, UnidentifiedImageError
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.config import Settings
from app.integrations.media_storage import MediaStorage, MediaStorageError, content_sha256
from app.models import AuditEvent, MediaAsset, MediaUploadSession, MediaVariant, MediaVersion, SiteRef
from app.services.sites import ServiceError

ALLOWED_IMAGE_TYPES = {"image/jpeg", "image/png", "image/webp", "image/gif"}
FORMAT_MEDIA_TYPES = {"JPEG": "image/jpeg", "PNG": "image/png", "WEBP": "image/webp", "GIF": "image/gif"}
VARIANT_WIDTHS = (("sm", 480), ("md", 960), ("lg", 1600))


class MediaService:
    def __init__(self, db: Session, storage: MediaStorage, settings: Settings) -> None:
        self.db = db
        self.storage = storage
        self.settings = settings

    def create_upload_intent(
        self, *, org_id: str, site_key: str, actor_sub: str, request_id: str,
        filename: str, media_type: str, byte_size: int, sha256: str, title: str | None,
    ) -> tuple[MediaUploadSession, str, dict[str, str]]:
        site = self._site(org_id, site_key)
        media_type = media_type.lower().strip()
        sha256 = sha256.lower().strip()
        if media_type not in ALLOWED_IMAGE_TYPES:
            raise ServiceError(422, "media_type_not_allowed", "Only raster images are accepted")
        if byte_size <= 0 or byte_size > self.settings.media_max_upload_bytes:
            raise ServiceError(422, "media_size_invalid", "Declared media size is not permitted")
        if not re.fullmatch(r"[0-9a-f]{64}", sha256):
            raise ServiceError(422, "media_checksum_invalid", "SHA-256 must be 64 lowercase hex characters")
        safe_filename = filename.strip()
        if not safe_filename or len(safe_filename) > 255:
            raise ServiceError(422, "media_filename_invalid", "Filename is required and must be at most 255 characters")

        now = datetime.now(timezone.utc)
        asset = MediaAsset(
            org_id=org_id, site_id=site.id, title=(title or safe_filename).strip()[:255],
            created_by=actor_sub,
        )
        self.db.add(asset)
        self.db.flush()
        key = f"originals/{site.id}/{sha256}"
        session = MediaUploadSession(
            org_id=org_id, site_id=site.id, asset_id=asset.id, filename=safe_filename,
            declared_media_type=media_type, declared_byte_size=byte_size,
            declared_sha256=sha256, object_key=key, status="pending",
            created_by=actor_sub, expires_at=now + timedelta(seconds=self.settings.media_upload_ttl_seconds),
        )
        self.db.add(session)
        self.db.flush()
        try:
            target = self.storage.create_upload_target(
                key=key, media_type=media_type, sha256=sha256,
                expires_seconds=self.settings.media_upload_ttl_seconds,
            )
        except MediaStorageError as exc:
            self.db.rollback()
            raise ServiceError(503, "media_storage_unavailable", "Media storage is unavailable") from exc
        self._audit(
            org_id, site.id, actor_sub, "media.upload_intent.create", "media_upload_session",
            str(session.id), request_id, {"asset_id": str(asset.id)},
        )
        self.db.commit()
        self.db.refresh(session)
        return session, target.url, target.headers

    def upload_catalog_image(
        self, *, org_id: str, site_key: str, actor_sub: str, request_id: str,
        filename: str, media_type: str, body: bytes,
    ) -> MediaVersion:
        session, _, _ = self.create_upload_intent(
            org_id=org_id, site_key=site_key, actor_sub=actor_sub, request_id=request_id,
            filename=filename, media_type=media_type, byte_size=len(body),
            sha256=content_sha256(body), title=None,
        )
        try:
            self.storage.put_private(key=session.object_key, body=body, media_type=session.declared_media_type)
        except MediaStorageError as exc:
            self._fail_session(session, "media_storage_unavailable")
            raise ServiceError(503, "media_storage_unavailable", "Media storage is unavailable") from exc
        return self.complete_upload(
            org_id=org_id, site_key=site_key, session_id=session.id,
            actor_sub=actor_sub, request_id=request_id,
        )

    def complete_upload(
        self, *, org_id: str, site_key: str, session_id: uuid.UUID,
        actor_sub: str, request_id: str,
    ) -> MediaVersion:
        site = self._site(org_id, site_key)
        session = self.db.scalar(
            select(MediaUploadSession).where(
                MediaUploadSession.id == session_id,
                MediaUploadSession.org_id == org_id,
                MediaUploadSession.site_id == site.id,
            ).with_for_update()
        )
        if session is None:
            raise ServiceError(404, "media_upload_not_found", "Upload session not found")
        if session.status == "completed":
            version = self._version(org_id, site.id, session.version_id)
            if version is None:
                raise ServiceError(409, "media_upload_corrupt", "Completed upload has no version")
            return version
        if session.status == "failed":
            raise ServiceError(409, "media_upload_failed", "Upload session has failed")
        if session.expires_at <= datetime.now(timezone.utc):
            self._fail_session(session, "media_upload_expired")
            raise ServiceError(410, "media_upload_expired", "Upload session has expired")

        try:
            body = self.storage.load_private(
                key=session.object_key,
                max_bytes=self.settings.media_max_upload_bytes,
            )
        except MediaStorageError as exc:
            self.db.rollback()
            raise ServiceError(503, "media_storage_unavailable", "Uploaded object is unavailable") from exc
        if len(body) != session.declared_byte_size:
            self._fail_session(session, "media_size_mismatch")
            raise ServiceError(422, "media_size_mismatch", "Uploaded size does not match declaration")
        if content_sha256(body) != session.declared_sha256:
            self._fail_session(session, "media_checksum_mismatch")
            raise ServiceError(422, "media_checksum_mismatch", "Uploaded checksum does not match declaration")

        try:
            image, actual_type = self._decode_image(body)
        except (UnidentifiedImageError, OSError, ValueError, Image.DecompressionBombError) as exc:
            self._fail_session(session, "media_invalid_image")
            raise ServiceError(422, "media_invalid_image", "Uploaded bytes are not a safe raster image") from exc
        if actual_type != session.declared_media_type:
            self._fail_session(session, "media_type_mismatch")
            raise ServiceError(422, "media_type_mismatch", "Decoded image type does not match declaration")

        version = MediaVersion(
            org_id=org_id, site_id=site.id, asset_id=session.asset_id,
            sha256=session.declared_sha256, byte_size=len(body), media_type=actual_type,
            width=image.width, height=image.height, original_key=session.object_key,
            created_by=actor_sub,
        )
        self.db.add(version)
        self.db.flush()
        variants = self._make_variants(image)
        try:
            for name, variant_body, width, height in variants:
                digest = hashlib.sha256(variant_body).hexdigest()
                key = f"variants/{site.id}/{version.id}/{name}-{digest}.webp"
                self.storage.put_public(key=key, body=variant_body, media_type="image/webp")
                self.db.add(MediaVariant(
                    org_id=org_id, site_id=site.id, version_id=version.id, name=name,
                    sha256=digest, byte_size=len(variant_body), media_type="image/webp",
                    width=width, height=height, object_key=key,
                ))
        except MediaStorageError as exc:
            self.db.rollback()
            raise ServiceError(503, "media_storage_unavailable", "Unable to create media variants") from exc

        now = datetime.now(timezone.utc)
        session.status = "completed"
        session.version_id = version.id
        session.completed_at = now
        self._audit(
            org_id, site.id, actor_sub, "media.upload.complete", "media_version",
            str(version.id), request_id, {"asset_id": str(session.asset_id), "sha256": version.sha256},
        )
        self.db.commit()
        return self._version(org_id, site.id, version.id) or version

    def list_assets(self, *, org_id: str, site_key: str) -> list[MediaAsset]:
        site = self._site(org_id, site_key)
        return list(self.db.scalars(
            select(MediaAsset).where(
                MediaAsset.org_id == org_id, MediaAsset.site_id == site.id,
                MediaAsset.archived_at.is_(None),
            ).options(selectinload(MediaAsset.versions).selectinload(MediaVersion.variants))
            .order_by(MediaAsset.created_at.desc())
        ).all())

    def get_asset(self, *, org_id: str, site_key: str, asset_id: uuid.UUID) -> MediaAsset:
        site = self._site(org_id, site_key)
        asset = self.db.scalar(
            select(MediaAsset).where(
                MediaAsset.org_id == org_id, MediaAsset.site_id == site.id, MediaAsset.id == asset_id,
            ).options(selectinload(MediaAsset.versions).selectinload(MediaVersion.variants))
        )
        if asset is None:
            raise ServiceError(404, "media_asset_not_found", "Media asset not found")
        return asset

    def archive_asset(
        self, *, org_id: str, site_key: str, asset_id: uuid.UUID,
        actor_sub: str, request_id: str,
    ) -> MediaAsset:
        asset = self.get_asset(org_id=org_id, site_key=site_key, asset_id=asset_id)
        if asset.archived_at is None:
            asset.archived_at = datetime.now(timezone.utc)
            self._audit(org_id, asset.site_id, actor_sub, "media.asset.archive", "media_asset", str(asset.id), request_id, {})
            self.db.commit()
            self.db.refresh(asset)
        return asset

    def variant_url(self, variant: MediaVariant) -> str:
        return self.storage.public_url(key=variant.object_key)

    def _site(self, org_id: str, site_key: str) -> SiteRef:
        site = self.db.scalar(select(SiteRef).where(
            SiteRef.org_id == org_id, SiteRef.site_key == site_key, SiteRef.active.is_(True)
        ))
        if site is None:
            raise ServiceError(404, "site_not_found", "Site not found")
        return site

    def _version(self, org_id: str, site_id: uuid.UUID, version_id: uuid.UUID | None) -> MediaVersion | None:
        if version_id is None:
            return None
        return self.db.scalar(select(MediaVersion).where(
            MediaVersion.org_id == org_id, MediaVersion.site_id == site_id, MediaVersion.id == version_id
        ).options(selectinload(MediaVersion.variants)))

    @staticmethod
    def _decode_image(body: bytes) -> tuple[Image.Image, str]:
        with Image.open(io.BytesIO(body)) as probe:
            probe.verify()
        with Image.open(io.BytesIO(body)) as source:
            media_type = FORMAT_MEDIA_TYPES.get(source.format or "")
            if media_type is None:
                raise ValueError("unsupported image format")
            frame = ImageOps.exif_transpose(source)
            frame.seek(0)
            return frame.convert("RGB"), media_type

    @staticmethod
    def _make_variants(image: Image.Image) -> list[tuple[str, bytes, int, int]]:
        results = []
        for name, max_width in VARIANT_WIDTHS:
            width = min(image.width, max_width)
            height = max(1, round(image.height * width / image.width))
            rendered = image.resize((width, height), Image.Resampling.LANCZOS) if width < image.width else image.copy()
            output = io.BytesIO()
            rendered.save(output, format="WEBP", quality=85, method=6)
            results.append((name, output.getvalue(), width, height))
        return results

    def _fail_session(self, session: MediaUploadSession, code: str) -> None:
        session.status = "failed"
        session.failure_code = code
        self.db.commit()

    def _audit(
        self, org_id: str, site_id: uuid.UUID, actor_sub: str, action: str,
        entity_type: str, entity_id: str, request_id: str, metadata: dict,
    ) -> None:
        self.db.add(AuditEvent(
            org_id=org_id, site_id=site_id, actor_sub=actor_sub, action=action,
            entity_type=entity_type, entity_id=entity_id, result="success",
            request_id=request_id, metadata_json=metadata,
        ))
