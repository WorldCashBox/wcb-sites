# WCB Sites — agent notes (through Slice 03)

- Product: independent Sites CMS modular monolith.
- Auth: fail-closed Office JWT with `aud=sites`, `modules` contains `sites`. Legacy module id `site` is not accepted.
- Canonical DB: PostgreSQL only. No SQLite fallback in production or integration tests.
- Office owns the platform site registry. Sites keeps only a tenant-scoped projection reconciled explicitly through `POST /api/v1/registry/reconcile` by an admin.
- A registry row may create/adopt/update `SiteRef` metadata, but must not synthesize content manifests or entries.
- Slice 04 is approved only for durable release/outbox/reconciliation/rollback
  on the existing `page.home@1` path. Media and public renderer cutover remain
  later slices.
- Release storage must stay outside the target Git checkout and must never
  write or remove legacy products, promotions, or article JSON.
- UI uses Office httpOnly cookie SSO; optional in-memory dev token only when NEXT_PUBLIC_SITES_ALLOW_DEV_TOKEN=1 (forbidden in production).
- Integration tests may DROP/TRUNCATE only disposable databases whose name ends with `_test`.
- Do not edit UI canon from here.
