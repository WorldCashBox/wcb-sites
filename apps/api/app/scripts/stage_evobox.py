"""Offline EVOBOX catalog staging. No database or publication side effects."""
import argparse
import hashlib
import json
from pathlib import Path

from jsonschema import Draft202012Validator

SCHEMA = Path(__file__).parents[1] / "manifests/worldcashbox/product_v1.json"


def stage(seed, runtime):
    rows = {}
    for batch in (seed, runtime):
        seen = set()
        for row in batch:
            slug = row["slug"]
            if not slug or slug in seen:
                raise ValueError(f"Invalid or duplicate slug: {slug}")
            seen.add(slug)
            rows[slug] = row

    validator = Draft202012Validator(json.loads(SCHEMA.read_text(encoding="utf8")))
    products, taxonomy, ids = [], {}, set()

    def category(label, parent=""):
        if not isinstance(label, str) or not label.strip():
            raise ValueError("Missing category")
        key = "cat_" + hashlib.sha256((parent + ":" + label).encode()).hexdigest()[:20]
        taxonomy[key] = {"label": label, "parent": parent or None}
        return key

    for source in rows.values():
        extra = source.copy()
        specs = extra.pop("specifications")
        values = {s["label"]: s["value"] for s in specs}
        if len(values) != len(specs):
            raise ValueError(f"Duplicate specification in {source['slug']}")
        item = {k: extra.pop(k) for k in ("id", "name", "image")}
        if item["id"] in ids:
            raise ValueError(f"Duplicate product ID: {item['id']}")
        ids.add(item["id"])
        item.update(category=category(extra.pop("category")),
                    description=extra.pop("fullDescription"), price=extra.pop("priceFromRub"),
                    features=extra.pop("highlights"), specifications=values,
                    images=extra.pop("gallery", []), gallery=[])
        if "subcategory" in extra:
            item["subcategory"] = category(extra.pop("subcategory"), item["category"])
        if extra["status"] not in ("current", "archive", "discontinued"):
            raise ValueError("Unknown EVOBOX status")
        validator.validate(item)
        products.append({"product": item, "evobox": extra,
                         "specOrder": list(values), "hasGallery": "gallery" in source})
    return {"taxonomy": taxonomy, "products": products}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("seed", type=Path)
    parser.add_argument("--runtime", type=Path)
    args = parser.parse_args()
    result = stage(json.loads(args.seed.read_text(encoding="utf8")),
                   json.loads(args.runtime.read_text(encoding="utf8")) if args.runtime else [])
    print(json.dumps(result, allow_nan=False))

def restore(record, taxonomy):
    """Project a staged card back to the storefront format."""
    item = record["product"]
    row = dict(record["evobox"])
    if not item.get("image"):
        raise ValueError(f"Missing storefront image for {item['id']}")
    row.update(id=item["id"], name=item["name"], image=item["image"],
               fullDescription=item["description"], priceFromRub=item.get("price", 0),
               highlights=item["features"])
    for key in ("category", "subcategory"):
        if key in item:
            row[key] = taxonomy[item[key]]["label"]
    specs = item.get("specifications", {})
    order = dict.fromkeys([*record["specOrder"], *specs])
    row["specifications"] = [{"label": k, "value": specs[k]} for k in order if k in specs]
    if record["hasGallery"] or item.get("images"):
        row["gallery"] = item.get("images", [])
    return row
