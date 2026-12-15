"""Explicit, single-use bootstrap for the reconciled wcb/evobox site."""
import argparse
import json
from pathlib import Path

from jsonschema import Draft202012Validator
from sqlalchemy import select

from app.scripts.stage_evobox import SCHEMA, stage


def prepare(seed, runtime):
    batch = stage(seed, runtime)
    groups = {}
    for key, row in batch["taxonomy"].items():
        if not row["parent"]:
            groups[key] = dict(id=key, name=row["label"], order=len(groups),
                               icon="box", subcategories=[])
        else:
            children = groups[row["parent"]]["subcategories"]
            children.append(dict(id=key, name=row["label"], order=len(children)))
    taxonomy = {"categories": list(groups.values())}
    tax_schema = json.loads(SCHEMA.with_name("catalog_taxonomy_v1.json").read_text("utf8"))
    Draft202012Validator(tax_schema).validate(taxonomy)
    schema = json.loads(SCHEMA.read_text("utf8"))
    schema["$id"] = "https://sites.worldcashbox.local/schemas/evobox/product@1"
    schema["properties"]["storefront"] = {
        "type": "object", "additionalProperties": False,
        "required": ["evobox", "specOrder", "hasGallery"],
        "properties": {
            "evobox": {"type": "object", "required": ["slug", "status"],
                       "properties": {
                           "slug": {"type": "string", "pattern": "^[a-z0-9]+(-[a-z0-9]+)*$"},
                           "status": {"enum": ["current", "archive", "discontinued"]}}},
            "specOrder": {"type": "array", "items": {"type": "string"}},
            "hasGallery": {"type": "boolean"}}}
    validator = Draft202012Validator(schema)
    products = []
    for record in batch["products"]:
        item = record.pop("product")
        item["storefront"] = record
        validator.validate(item)
        products.append(item)
    return tax_schema, taxonomy, schema, products


def bootstrap(db, prepared):
    from app.models import ContentType, SiteRef
    from app.seed import CATALOG_TAXONOMY_UI_SCHEMA, PRODUCT_UI_SCHEMA, SEED_ORG_ID, _seed_content

    tax_schema, taxonomy, schema, products = prepared
    site = db.scalar(select(SiteRef).where(
        SiteRef.org_id == SEED_ORG_ID, SiteRef.site_key == "evobox",
        SiteRef.active.is_(True), SiteRef.registry_id.is_not(None)
    ).with_for_update())
    if not site:
        raise ValueError("Reconcile active EVOBOX in Office first")
    if db.scalar(select(ContentType.id).where(
        ContentType.site_id == site.id, ContentType.org_id == site.org_id,
        ContentType.key.in_(["catalog.taxonomy", "product"]))):
        raise ValueError("Catalog already configured")
    _seed_content(db, site, key="catalog.taxonomy", schema_version=1,
                  entry_key="catalog:taxonomy", schema=tax_schema,
                  ui_schema=CATALOG_TAXONOMY_UI_SCHEMA, default_payload=taxonomy)
    for item in products:
        _, entry, _, _ = _seed_content(
            db, site, key="product", schema_version=1, entry_key="product:" + item["id"],
            schema=schema, ui_schema=PRODUCT_UI_SCHEMA, default_payload=item)
        entry.website_visible = False
    db.flush()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("seed", type=Path)
    parser.add_argument("--runtime", type=Path)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    data = prepare(json.loads(args.seed.read_text("utf8")),
                   json.loads(args.runtime.read_text("utf8")) if args.runtime else [])
    print(len(data[3]), "products validated")
    if args.apply:
        from app.db import SessionLocal
        with SessionLocal.begin() as session:
            bootstrap(session, data)
        print("Imported hidden products")
