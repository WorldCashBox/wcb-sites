from __future__ import annotations

import base64
import hashlib
from dataclasses import dataclass
from typing import Protocol

from app.config import Settings


class MediaStorageError(Exception):
    pass


@dataclass(frozen=True)
class UploadTarget:
    url: str
    headers: dict[str, str]


class MediaStorage(Protocol):
    def create_upload_target(
        self, *, key: str, media_type: str, sha256: str, expires_seconds: int
    ) -> UploadTarget: ...

    def load_private(self, *, key: str, max_bytes: int) -> bytes: ...

    def put_private(self, *, key: str, body: bytes, media_type: str) -> None: ...

    def put_public(self, *, key: str, body: bytes, media_type: str) -> None: ...

    def public_url(self, *, key: str) -> str: ...


class S3MediaStorage:
    def __init__(self, settings: Settings) -> None:
        try:
            import boto3
            from botocore.config import Config
        except ImportError as exc:  # pragma: no cover - packaging failure
            raise RuntimeError("boto3 is required for S3 media storage") from exc

        required = {
            "MEDIA_S3_BUCKET": settings.media_s3_bucket,
            "MEDIA_S3_ACCESS_KEY_ID": settings.media_s3_access_key_id,
            "MEDIA_S3_SECRET_ACCESS_KEY": settings.media_s3_secret_access_key,
            "MEDIA_PUBLIC_BASE_URL": settings.media_public_base_url,
        }
        if missing := [name for name, value in required.items() if not value.strip()]:
            raise RuntimeError(f"Media storage configuration is incomplete: {', '.join(missing)}")
        self.bucket = settings.media_s3_bucket
        self.base_url = settings.media_public_base_url.rstrip("/")
        self.client = boto3.client(
            "s3",
            endpoint_url=settings.media_s3_endpoint_url or None,
            region_name=settings.media_s3_region or None,
            aws_access_key_id=settings.media_s3_access_key_id,
            aws_secret_access_key=settings.media_s3_secret_access_key,
            config=Config(
                signature_version="s3v4",
                # Beget S3 rejects the newer default flexible checksums.
                request_checksum_calculation="when_required",
                response_checksum_validation="when_required",
            ),
        )

    def create_upload_target(
        self, *, key: str, media_type: str, sha256: str, expires_seconds: int
    ) -> UploadTarget:
        checksum = base64.b64encode(bytes.fromhex(sha256)).decode("ascii")
        params = {
            "Bucket": self.bucket,
            "Key": key,
            "ContentType": media_type,
            "ChecksumSHA256": checksum,
        }
        try:
            url = self.client.generate_presigned_url(
                "put_object", Params=params, ExpiresIn=expires_seconds, HttpMethod="PUT"
            )
        except Exception as exc:
            raise MediaStorageError("Unable to create upload target") from exc
        return UploadTarget(
            url=url,
            headers={"Content-Type": media_type, "x-amz-checksum-sha256": checksum},
        )

    def load_private(self, *, key: str, max_bytes: int) -> bytes:
        try:
            response = self.client.get_object(Bucket=self.bucket, Key=key)
            body = response["Body"].read(max_bytes + 1)
        except Exception as exc:
            raise MediaStorageError("Unable to load uploaded object") from exc
        if len(body) > max_bytes:
            raise MediaStorageError("Uploaded object exceeds the permitted size")
        return body

    def put_public(self, *, key: str, body: bytes, media_type: str) -> None:
        try:
            self.client.put_object(
                Bucket=self.bucket,
                Key=key,
                Body=body,
                ContentType=media_type,
                CacheControl="public, max-age=31536000, immutable",
            )
        except Exception as exc:
            raise MediaStorageError("Unable to store media variant") from exc

    def put_private(self, *, key: str, body: bytes, media_type: str) -> None:
        try:
            self.client.put_object(
                Bucket=self.bucket,
                Key=key,
                Body=body,
                ContentType=media_type,
            )
        except Exception as exc:
            raise MediaStorageError("Unable to store media original") from exc

    def public_url(self, *, key: str) -> str:
        return f"{self.base_url}/{key}"


def content_sha256(body: bytes) -> str:
    return hashlib.sha256(body).hexdigest()
