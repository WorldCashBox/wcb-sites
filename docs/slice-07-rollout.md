# Slice 07 dark catalog rollout (no public cutover)

Operator checklist for production import + dark release drill.

## Preconditions

- Deploy Sites API/worker with Alembic `0010_catalog_release_stream`.
- Deploy WorldCashbox site build that includes `/api/cms-catalog-release/*`.
- Set distinct secrets:
  - `RELEASE_CATALOG_DELIVERY_SECRET` / `CMS_CATALOG_RELEASE_DELIVERY_SECRET`
  - must differ from content release and preview secrets
- Set `CMS_CATALOG_RELEASE_STORAGE_ROOT` outside the Git checkout
  (production target: `/var/lib/worldcashbox/cms-catalog-releases`).
- Confirm public `/catalog`, `/products/*`, sitemap, and hashes of
  `data/products.json` / `data/categories.json` are unchanged before/after.

## Backup (required before import)

1. Create a dated PostgreSQL dump of the Sites DB.
2. Verify dump integrity (`pg_restore --list` or equivalent).
3. Hash legacy catalog files on the site host.
4. Explicitly note: a host-local dump does **not** survive loss of the VPS disk.
   Keep an off-host copy if rollback must outlive the server.

## Offline inventory (no DB)

```bash
python scripts/catalog_inventory_hash.py /path/to/worldcashbox-checkout
```

Expected counts: 1575 products, 5 categories, 46 subcategories.
Record `data/products.json` and `data/categories.json` hashes before and after
the drill — they must be unchanged by dark delivery.

## Catalog import commands

```bash
# dry-run (writes report only)
python scripts/import_legacy_site.py \
  --catalog --dry-run \
  --database-url "$SITES_DATABASE_URL" \
  --org-id wcb --site-key worldcashbox \
  --source-root /path/to/worldcashbox-checkout \
  --actor-sub operator \
  --report /tmp/catalog-import-dry-run.json

# apply
python scripts/import_legacy_site.py \
  --catalog \
  --database-url "$SITES_DATABASE_URL" \
  --org-id wcb --site-key worldcashbox \
  --source-root /path/to/worldcashbox-checkout \
  --actor-sub operator \
  --report /tmp/catalog-import.json
```

1. `alembic upgrade head` then smoke `downgrade -1` / `upgrade head` in staging.
2. Dry-run catalog import with inventory report (hashes + SKU/taxonomy counts).
3. Import catalog (idempotent — re-run must create no duplicates).
4. Create catalog release via `POST .../catalog/releases`.
5. Confirm worker delivers to catalog receiver; `GET .../catalog/deployment`
   reaches `in_sync`.
6. Replay identical body → receiver `replay=true`, no public HTML change.
7. Rollback catalog release → new higher catalog number.
8. Forward release again.
9. Verify content stream `worldcashbox@2` pin/health unchanged.

## Offline inventory baseline (slice05 worktree, 2026-09-22)

| Metric | Value |
|--------|-------|
| products | 1575 |
| categories / subcategories | 5 / 46 |
| image refs present / missing | 275 / 0 |
| `data/products.json` sha256 | `2e067e9c6a7dc8f553a7c26fa5dee41bc6fe1ae4394ef2f7ee5a18328714cd53` |
| `data/categories.json` sha256 | `5659c75eb88f64f9ec6f5a47760d2b6acc521e1207ccd2e6d00e01cb6c50f899` |

Re-run `scripts/catalog_inventory_hash.py` on the production checkout before and
after the dark drill; hashes must match.

## Production drill gate

Live backup → import → catalog release → rollback on production requires:

1. Operator-confirmed PostgreSQL dump (off-host copy preferred).
2. Distinct `RELEASE_CATALOG_DELIVERY_SECRET` already installed on CMS + site.
3. Explicit go-ahead — this agent does not invent or print production secrets.

- Dark snapshot contains all admissible SKUs + taxonomy.
- Receiver catalog `in_sync`.
- Content pin/health and public catalog pages / legacy JSON hashes unchanged.
- Oversized or corrupt catalog snapshots fail closed.
