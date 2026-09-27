# Slice 08 — public catalog cutover

Status: **live on production** (worldcashbox.ru). Verified via
`GET /api/health` → `catalog_renderer: "cms"`.

## Decision

Public catalog routes (`/catalog`, `/products/*`, related APIs) read a
**pinned** `worldcashbox-catalog@1` snapshot through site
`lib/cms-catalog-public`, not live Sites DB and not `data/products.json` as
source of truth.

Slice 07 delivery remains unchanged: catalog releases land in
`CMS_CATALOG_RELEASE_STORAGE_ROOT` and never write legacy JSON or images.
Slice 08 only switches the **reader** and retires site admin JSON writers when
mode is `cms`.

## Site environment (server-only)

| Variable | Role |
|---|---|
| `CMS_CATALOG_PUBLIC_RENDER_MODE` | `legacy` \| `shadow` \| `cms` (production: `cms`) |
| `CMS_CATALOG_PUBLIC_RELEASE_ID` | UUID of the release the public site serves |
| `CMS_CATALOG_RELEASE_STORAGE_ROOT` | Absolute store used by the dark receiver and the public reader (must stay outside Git; not nested under content release storage) |

`shadow` reads the pin for health/diff paths but keeps public HTML on legacy.
`cms` serves the pin publicly and returns retired/409 on legacy admin JSON
writes.

## Operator loop

```text
edit products/taxonomy in Sites (or SBIS → CMS sync)
  → POST .../catalog/releases  (deliver to site store)
  → wait catalog deployment in_sync
  → set CMS_CATALOG_PUBLIC_RELEASE_ID to that release UUID + reload site
```

Important: a successful catalog delivery does **not** auto-update the public
pin. Until re-pin, visitors keep seeing the previous release.

SBIS sync creates CMS revisions only; it never publishes or re-pins.

## Rollback

1. Point `CMS_CATALOG_PUBLIC_RELEASE_ID` at a previous good release UUID and
   reload the site process, **or**
2. Set `CMS_CATALOG_PUBLIC_RENDER_MODE=legacy` to fall back to
   `data/products.json` / `data/categories.json` (emergency only).

Legacy JSON remains on disk as fallback material; do not treat it as the
editorial source of truth while mode is `cms`.

## Smoke checklist (prod)

Recorded 2026-09-28:

1. `GET https://worldcashbox.ru/api/health` →
   `{"status":"ok","catalog_renderer":"cms","renderer":"cms",…}` ✅
2. `GET /catalog` → 200; `GET /products/1106` → 200 (≈70 KiB HTML, product
   card present on catalog). ✅
3. Legacy admin JSON writes: unauthenticated `POST /api/admin/products` → 401
   (auth before retirement). With session + `cms` mode the handler returns
   `409 legacy_catalog_read_only` (`isCmsCatalogWriteRetired`). Not probed with
   a live admin cookie to avoid mutating prod. ✅ code + mode confirmed
4. Site store: `GET /api/cms-catalog-release/deployment` → 200,
   `release_id=423f1100-1cdd-4b3b-8c07-0506c7613db0` (observed). Sites UI
   sync_state `in_sync` is authoritative for CMS↔receiver; a newer delivered
   release does **not** become public until `CMS_CATALOG_PUBLIC_RELEASE_ID`
   is updated. ✅

## Boundaries

Included: public pin reader, admin write retirement in `cms`, SBIS→CMS path,
docs/UI catch-up for the pin model.

Excluded: auto-publish-on-sync, deleting legacy JSON, SEO/`site_settings` in
catalog. Blog stream public cutover: [Slice 09](slice-09-blog-public-cutover.md).
