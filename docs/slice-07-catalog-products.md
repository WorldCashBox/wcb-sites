# Slice 07 — dark catalog CMS (products + taxonomy)

Status: dark rollout complete on production, 2026-09-22.

## Decision

Slice 07 adds tenant-scoped catalog content to Sites CMS and delivers it as an
independent dark release stream. At the time of this drill the public
WorldCashbox renderer still read `data/products.json` and `data/categories.json`.
**Public cutover is closed in [Slice 08](slice-08-catalog-public-cutover.md)**
(pinned CMS catalog reader; production `catalog_renderer=cms`).

Chosen architecture:

- separate renderer contract `worldcashbox-catalog@1`;
- separate release stream `catalog` (numbers, outbox, observed deployment);
- separate site receiver storage/secret/endpoints;
- SBIS sync writes CMS product revisions and does **not** auto-publish releases
  in this slice.

## Content contracts

### `catalog.taxonomy@1`

Single entry per site with `entry_key=catalog:taxonomy`. Payload is the ordered
category tree matching legacy `data/categories.json`:

- `categories[]` with `id` (`^[a-z0-9_]+$`), `name`, `icon`, `order`,
  `subcategories[{id,name,order}]`.

### `product@1`

One entry per SKU with `entry_key=product:{id}` where `id` is the legacy string
product id (URL-stable). Payload preserves:

- identity: `id`, optional `sbisId` / `sbisPriceListId` / `sbisWarehouseId`;
- merchandising: `name`, `category`, `subcategory`, `description`, `features`,
  `specifications`, variant fields;
- commerce: `price`, `stock`, `inStock`, `priceUpdatedAt`, `stockUpdatedAt`,
  `createdAt`;
- media: ordered `gallery` of media refs (`asset_id`, `version_id`, `variant`,
  `alt`). Empty gallery is allowed; legacy `image` / `images` paths may be kept
  for import fidelity but public cutover maps from `gallery`.

Missing source images during import keep the product with an empty gallery and
are listed in the import report. Taxonomy mismatch or invalid required fields
block that SKU.

## Release contract `worldcashbox-catalog@1`

Envelope mirrors content releases but:

- `renderer_contract=worldcashbox-catalog@1`;
- `stream=catalog` in CMS tables / outbox routing;
- entries[0] must be `catalog.taxonomy@1` / `catalog:taxonomy`;
- remaining entries are `product@1` with unique `product:{id}` keys matching
  `payload.id`;
- `assets` is the exact media closure of gallery refs;
- catalog snapshot byte limit is independent of the 1 MiB content limit
  (default 10 MiB).

Rollback creates a new higher `catalog` release number from the exact target
snapshot. Content stream `worldcashbox@1/@2` is unchanged.

## Delivery topology

```text
Sites CMS (stream=catalog)
  -> outbox topic release.deliver (shared; payload.stream=catalog)
  -> worker routes by release.stream to catalog secret/paths
  -> POST /api/cms-catalog-release/receive
  -> CMS_CATALOG_RELEASE_STORAGE_ROOT (outside checkout)
  -> active.json pointer for catalog only
```

Delivery keys remain `release.deliver:{id}` (+ retry generation). Observed
deployments are keyed by `(org, site, environment, stream)` so content and
catalog pins never overwrite each other.

Receiver never writes `products.json`, `categories.json`, or `public/images`.
HMAC secret must differ from content release and preview secrets.

## SBIS sync (Slice 07)

`POST .../products/sbis-sync` applies price/stock/name patches in one DB
transaction. Revisions are created only when payload fields change. Absence from
a SBIS batch never auto-archives a product. Sync never enqueues a release.
The website sync reads active product revisions from Sites CMS, including
hidden entries, pages through the complete SBIS price list, and matches only
exact SBIS IDs/codes/articles. It does not use name or partial-string matches;
ambiguous identities are reported and skipped.

### Integration ownership

Sites CMS is the receiver for SBIS product updates. The scoped
`GET .../products/sbis-sync-source` endpoint exposes the active CMS inventory
to the integration, and `POST .../products/sbis-sync` applies its updates.
Sites CMS does not call the SBIS API itself, and its product editor has no
control that starts an SBIS import.

The component that reads SBIS and calls these endpoints is not implemented in
this Sites CMS repository. Verify its deployed location and operator entry
point separately, then document its trigger, schedule, and credential owner in
that component's repository or runbook. Do not infer a CMS import button from
the receiver API. The legacy `worldcashbox.ru/admin/products` importer exists
in public-site code; use it only after confirming that it is the active
production path.

## Boundaries

### Category editor inventory

The category editor reads `GET .../products/taxonomy-summary` instead of full
product revisions. The tenant-scoped response contains active entries, visibility,
revision IDs and numbers, and only product ID, name, category and subcategory.
Revision IDs remain the concurrency guard for reassignment and archive. The
product editor and integration endpoints continue to use their existing contracts.
This reduces response size; it does not paginate the inventory or establish a
measured improvement in page load time.

Included: schemas, seed, API, editors, import, catalog release/retry/rollback,
dark receiver, stream isolation tests, production import drill.

Excluded: public reader cutover, retiring site admin/SBIS JSON writers, articles,
SEO site_settings migrated into catalog, automatic publish-on-sync.

## Acceptance

- Import dry-run reports inventory hashes for products, categories and images.
- Re-import of identical inventory creates no duplicates.
- Dark catalog release reaches receiver `in_sync` without changing public HTML,
  product URLs, sitemap or legacy JSON hashes.
- Content pin/health (`worldcashbox@2`) remains unaffected.
- Oversized or corrupt catalog snapshots fail closed.
