"""Unit tests for catalog import inventory planning (no DB required)."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock

from app.services.legacy_import import LegacySiteImporter


SAMPLE_CATEGORIES = [
    {
        "id": "equipment",
        "name": "Оборудование",
        "icon": "x",
        "order": 0,
        "subcategories": [{"id": "pos", "name": "POS", "order": 0}],
    }
]


class CatalogImportInventoryTests(unittest.TestCase):
    def test_missing_image_yields_empty_gallery_plan(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "data").mkdir()
            products = [
                {
                    "id": "sku-1",
                    "name": "Касса",
                    "category": "equipment",
                    "subcategory": "pos",
                    "description": "d",
                    "features": ["f"],
                    "image": "/images/missing.png",
                }
            ]
            (root / "data" / "products.json").write_text(
                json.dumps(products), encoding="utf-8"
            )
            (root / "data" / "categories.json").write_text(
                json.dumps(SAMPLE_CATEGORIES), encoding="utf-8"
            )

            db = MagicMock()
            # Site lookup
            site = MagicMock()
            site.org_id = "wcb"
            site.id = "00000000-0000-0000-0000-000000000001"
            site.site_key = "worldcashbox"
            taxonomy_type = MagicMock()
            taxonomy_type.id = "00000000-0000-0000-0000-000000000002"
            taxonomy_type.json_schema = {
                "type": "object",
                "additionalProperties": True,
            }
            product_type = MagicMock()
            product_type.id = "00000000-0000-0000-0000-000000000003"
            product_type.json_schema = {
                "type": "object",
                "additionalProperties": True,
            }

            def scalar(stmt):
                # First call: site; later content types / entries return None-ish
                text = str(stmt)
                if "site_refs" in text.lower() or "SiteRef" in text:
                    return site
                return None

            db.scalar.side_effect = lambda stmt: site

            importer = LegacySiteImporter(db, MagicMock())
            importer._content_type = MagicMock(side_effect=[taxonomy_type, product_type])
            importer._plan_entry = MagicMock()
            importer._dry_run_ref = MagicMock(
                return_value={
                    "asset_id": "00000000-0000-0000-0000-000000000010",
                    "version_id": "00000000-0000-0000-0000-000000000011",
                    "variant": "lg",
                }
            )

            report = importer.run_catalog(
                org_id="wcb",
                site_key="worldcashbox",
                source_root=root,
                actor_sub="tester",
                dry_run=True,
            )
            self.assertEqual(report["counts"]["products_accepted"], 1)
            self.assertEqual(report["counts"]["missing_images"], 1)
            self.assertTrue(report["release_ready"])
            # No media files present → dry-run refs never called for images
            importer._plan_entry.assert_called()

    def test_taxonomy_mismatch_blocks_sku(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "data").mkdir()
            products = [
                {
                    "id": "sku-bad",
                    "name": "Bad",
                    "category": "nope",
                    "description": "d",
                    "features": ["f"],
                }
            ]
            (root / "data" / "products.json").write_text(
                json.dumps(products), encoding="utf-8"
            )
            (root / "data" / "categories.json").write_text(
                json.dumps(SAMPLE_CATEGORIES), encoding="utf-8"
            )
            db = MagicMock()
            site = MagicMock()
            site.org_id = "wcb"
            site.id = "00000000-0000-0000-0000-000000000001"
            taxonomy_type = MagicMock()
            taxonomy_type.json_schema = {"type": "object", "additionalProperties": True}
            product_type = MagicMock()
            product_type.json_schema = {"type": "object", "additionalProperties": True}
            db.scalar.return_value = site
            importer = LegacySiteImporter(db, MagicMock())
            importer._content_type = MagicMock(side_effect=[taxonomy_type, product_type])
            importer._plan_entry = MagicMock()
            report = importer.run_catalog(
                org_id="wcb",
                site_key="worldcashbox",
                source_root=root,
                actor_sub="tester",
                dry_run=True,
            )
            self.assertEqual(report["counts"]["products_blocked"], 1)
            self.assertEqual(report["blocked"][0]["reason"], "taxonomy_category_mismatch")
            self.assertFalse(report["release_ready"])

    def test_negative_stock_and_long_name_are_normalized(self):
        from app.services.product_normalize import normalize_product_payload_for_schema

        payload = {
            "id": "sku-neg",
            "name": "x" * 350,
            "stock": -12,
            "inStock": True,
            "price": -3.5,
        }
        notes = normalize_product_payload_for_schema(payload)
        self.assertEqual(payload["stock"], 0)
        self.assertEqual(payload["inStock"], False)
        self.assertEqual(payload["price"], 0)
        self.assertEqual(len(payload["name"]), 300)
        fields = {note["field"] for note in notes}
        self.assertEqual(fields, {"stock", "inStock", "price", "name"})

    def test_catalog_import_accepts_negative_stock_after_normalize(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "data").mkdir()
            products = [
                {
                    "id": "sku-1",
                    "name": "Касса",
                    "category": "equipment",
                    "subcategory": "pos",
                    "description": "d",
                    "features": ["f"],
                    "stock": -1,
                    "inStock": True,
                },
                {
                    "id": "sku-long",
                    "name": "N" * 400,
                    "category": "equipment",
                    "subcategory": "pos",
                    "description": "d",
                    "features": ["f"],
                },
            ]
            (root / "data" / "products.json").write_text(
                json.dumps(products), encoding="utf-8"
            )
            (root / "data" / "categories.json").write_text(
                json.dumps(SAMPLE_CATEGORIES), encoding="utf-8"
            )
            db = MagicMock()
            site = MagicMock()
            site.org_id = "wcb"
            site.id = "00000000-0000-0000-0000-000000000001"
            taxonomy_type = MagicMock()
            taxonomy_type.json_schema = {"type": "object", "additionalProperties": True}
            product_type = MagicMock()
            product_type.json_schema = {
                "type": "object",
                "required": ["id", "name", "category", "description", "features", "gallery"],
                "properties": {
                    "id": {"type": "string"},
                    "name": {"type": "string", "maxLength": 300},
                    "category": {"type": "string"},
                    "subcategory": {"type": "string"},
                    "description": {"type": "string"},
                    "features": {"type": "array"},
                    "gallery": {"type": "array"},
                    "stock": {"type": "number", "minimum": 0},
                    "inStock": {"type": "boolean"},
                    "price": {"type": "number", "minimum": 0},
                },
                "additionalProperties": True,
            }
            db.scalar.return_value = site
            importer = LegacySiteImporter(db, MagicMock())
            importer._content_type = MagicMock(side_effect=[taxonomy_type, product_type])
            importer._plan_entry = MagicMock()
            report = importer.run_catalog(
                org_id="wcb",
                site_key="worldcashbox",
                source_root=root,
                actor_sub="tester",
                dry_run=True,
            )
            self.assertEqual(report["counts"]["products_blocked"], 0)
            self.assertEqual(report["counts"]["products_accepted"], 2)
            self.assertEqual(report["counts"]["products_normalized"], 2)
            self.assertTrue(report["release_ready"])


if __name__ == "__main__":
    unittest.main()
