from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "apps" / "api"))

from sqlalchemy import create_engine  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402

from app.config import Settings  # noqa: E402
from app.integrations.media_storage import S3MediaStorage  # noqa: E402
from app.services.legacy_import import (  # noqa: E402
    LegacyImportError,
    LegacySiteImporter,
    load_expected_inventory,
)


class _DryRunStorage:
    def __getattr__(self, name):
        raise RuntimeError(f"Dry-run unexpectedly attempted media storage operation: {name}")


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Deterministically import legacy WorldCashBox promotions/hero "
            "or dark catalog (taxonomy + products)"
        )
    )
    parser.add_argument("--database-url", required=True)
    parser.add_argument("--org-id", required=True)
    parser.add_argument("--site-key", required=True)
    parser.add_argument("--source-root", required=True, type=Path)
    parser.add_argument("--actor-sub", required=True)
    parser.add_argument("--expected-inventory", type=Path)
    parser.add_argument("--report", type=Path)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument(
        "--catalog",
        action="store_true",
        help="Import catalog.taxonomy@1 + product@1 (Slice 07 dark catalog).",
    )
    parser.add_argument("--hero-left")
    parser.add_argument("--hero-right")
    parser.add_argument(
        "--placeholder-missing-media",
        action="store_true",
        help=(
            "Import promotions whose banner files are missing using a shared "
            "1x1 placeholder media asset. Legacy image paths are preserved. "
            "Hero images still fail closed. Ignored with --catalog."
        ),
    )
    parser.add_argument(
        "--omit-missing-promotions",
        action="store_true",
        help="Deprecated alias for --placeholder-missing-media.",
    )
    return parser


def main() -> int:
    args = _parser().parse_args()
    if not args.catalog and (not args.hero_left or not args.hero_right):
        raise SystemExit("--hero-left and --hero-right are required unless --catalog")
    settings = Settings(database_url=args.database_url)
    if not settings.database_configured():
        raise SystemExit("--database-url must be an explicit PostgreSQL URL")
    source_root = args.source_root.resolve(strict=True)
    if args.report is not None:
        report_path = args.report.resolve()
        if report_path == source_root or source_root in report_path.parents:
            raise SystemExit("--report must be outside --source-root")
    expected = (
        load_expected_inventory(args.expected_inventory)
        if args.expected_inventory is not None
        else None
    )
    engine = create_engine(args.database_url, future=True)
    try:
        with Session(engine, autoflush=False, future=True) as db:
            storage = _DryRunStorage() if args.dry_run else S3MediaStorage(settings)
            importer = LegacySiteImporter(db, storage)
            try:
                if args.catalog:
                    report = importer.run_catalog(
                        org_id=args.org_id,
                        site_key=args.site_key,
                        source_root=source_root,
                        actor_sub=args.actor_sub,
                        dry_run=args.dry_run,
                        expected_inventory=expected,
                    )
                else:
                    report = importer.run(
                        org_id=args.org_id,
                        site_key=args.site_key,
                        source_root=source_root,
                        hero_left=args.hero_left,
                        hero_right=args.hero_right,
                        actor_sub=args.actor_sub,
                        dry_run=args.dry_run,
                        expected_inventory=expected,
                        placeholder_missing_media=(
                            args.placeholder_missing_media or args.omit_missing_promotions
                        ),
                    )
            except Exception:
                db.rollback()
                raise
    except LegacyImportError as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False))
        return 2
    finally:
        engine.dispose()
    rendered = json.dumps({"ok": True, **report}, ensure_ascii=False, sort_keys=True, indent=2)
    if args.report is not None:
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(rendered + "\n", encoding="utf-8")
    print(rendered)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
