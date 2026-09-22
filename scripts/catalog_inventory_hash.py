#!/usr/bin/env python3
"""Offline catalog inventory hash report for Slice 07 rollout (no DB)."""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main() -> int:
    if len(sys.argv) != 2:
        print("usage: catalog_inventory_hash.py <source-root>", file=sys.stderr)
        return 2
    root = Path(sys.argv[1]).resolve(strict=True)
    products_path = root / "data" / "products.json"
    categories_path = root / "data" / "categories.json"
    products = json.loads(products_path.read_text(encoding="utf-8"))
    categories = json.loads(categories_path.read_text(encoding="utf-8"))
    if isinstance(products, dict):
        products = products.get("products", [])
    if isinstance(categories, dict):
        categories = categories.get("categories", [])
    image_paths: set[str] = set()
    for item in products:
        if not isinstance(item, dict):
            continue
        if isinstance(item.get("image"), str) and item["image"].strip():
            image_paths.add(item["image"])
        if isinstance(item.get("images"), list):
            for path in item["images"]:
                if isinstance(path, str) and path.strip():
                    image_paths.add(path)

    inventory = {
        "data/products.json": sha256(products_path),
        "data/categories.json": sha256(categories_path),
    }
    missing = []
    for supplied in sorted(image_paths):
        relative = (
            f"public/{supplied.lstrip('/')}"
            if supplied.startswith("/")
            else supplied.replace("\\", "/")
        )
        path = root / relative
        if path.is_file():
            inventory[relative] = sha256(path)
        else:
            missing.append(relative)

    report = {
        "source_root": str(root),
        "counts": {
            "products": len(products),
            "categories": len(categories),
            "subcategories": sum(
                len(item.get("subcategories") or [])
                for item in categories
                if isinstance(item, dict)
            ),
            "image_refs": len(image_paths),
            "images_present": len(image_paths) - len(missing),
            "images_missing": len(missing),
        },
        "inventory": inventory,
        "missing_images": missing,
    }
    print(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
