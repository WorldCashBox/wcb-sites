"""Import legacy worldcashbox article JSON files into Sites CMS article@1.

Usage (from apps/api with DATABASE_URL configured):

  python -m app.scripts.import_legacy_articles \\
    --source-dir /path/to/data/articles \\
    --expected-inventory /path/to/article-hashes.json

Never publishes a blog release. Idempotent: unchanged payloads skip revisions.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
import uuid
from pathlib import Path

from app.db import SessionLocal
from app.security import load_article_schema, validate_payload
from app.seed import seed
from app.services.sites import SitesService


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _load_expected(path: Path | None) -> dict[str, str]:
    if path is None:
        return {}
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise SystemExit("expected inventory must be a JSON object of slug → sha256")
    return {str(k): str(v).lower() for k, v in payload.items()}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-dir", type=Path, required=True)
    parser.add_argument("--expected-inventory", type=Path, default=None)
    parser.add_argument("--org-id", default="wcb")
    parser.add_argument("--site-key", default="worldcashbox")
    parser.add_argument("--actor-sub", default="import:legacy-articles")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)

    source_dir = args.source_dir.resolve(strict=True)
    if not source_dir.is_dir():
        raise SystemExit(f"source dir is not a directory: {source_dir}")

    expected = _load_expected(args.expected_inventory)
    files = sorted(source_dir.glob("*.json"))
    if not files:
        raise SystemExit(f"no article JSON files in {source_dir}")

    schema = load_article_schema()
    articles: list[dict] = []
    hashes: dict[str, str] = {}
    for path in files:
        raw = path.read_bytes()
        digest = hashlib.sha256(raw).hexdigest()
        try:
            payload = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise SystemExit(f"{path.name}: invalid JSON ({exc})") from exc
        if not isinstance(payload, dict):
            raise SystemExit(f"{path.name}: article must be an object")
        slug = payload.get("slug")
        if not isinstance(slug, str) or not slug:
            raise SystemExit(f"{path.name}: missing slug")
        if path.stem != slug:
            raise SystemExit(f"{path.name}: filename stem must equal slug ({slug})")
        errors = validate_payload(schema, payload)
        if errors:
            raise SystemExit(f"{path.name}: schema errors: {errors}")
        if slug in hashes:
            raise SystemExit(f"duplicate slug: {slug}")
        if expected and expected.get(slug) != digest:
            raise SystemExit(
                f"{path.name}: sha256 mismatch for {slug} "
                f"(got {digest}, expected {expected.get(slug)})"
            )
        hashes[slug] = digest
        articles.append(payload)

    if expected:
        missing = sorted(set(expected) - set(hashes))
        if missing:
            raise SystemExit(f"missing expected articles: {missing}")

    print(json.dumps({"count": len(articles), "slugs": sorted(hashes), "hashes": hashes}, ensure_ascii=False, indent=2))
    if args.dry_run:
        return 0

    db = SessionLocal()
    try:
        seed(session=db)
        service = SitesService(db)
        results = []
        for article in articles:
            result = service.upsert_article(
                org_id=args.org_id,
                site_key=args.site_key,
                actor_sub=args.actor_sub,
                payload=article,
                request_id=f"import-articles-{uuid.uuid4()}",
            )
            results.append(result)
        summary = {
            "created": sum(1 for r in results if r["status"] == "created"),
            "updated": sum(1 for r in results if r["status"] == "updated"),
            "unchanged": sum(1 for r in results if r["status"] == "unchanged"),
            "results": results,
        }
        print(json.dumps(summary, ensure_ascii=False, indent=2))
    finally:
        db.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
