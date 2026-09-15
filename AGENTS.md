# WCB Sites — agent notes (through Slice 02B)

- Product: independent Sites CMS modular monolith.
- Auth: fail-closed Office JWT with `aud=sites`, `modules` contains `sites`. Legacy module id `site` is not accepted.
- Canonical DB: PostgreSQL only. No SQLite fallback in production or integration tests.
- Office owns the platform site registry. Sites keeps only a tenant-scoped projection reconciled explicitly through `POST /api/v1/registry/reconcile` by an admin.
- A registry row may create/adopt/update `SiteRef` metadata, but must not synthesize content manifests or entries.
- Do not implement publish/release/outbox/media/receiver until a later approved slice.
- UI uses Office httpOnly cookie SSO; optional in-memory dev token only when NEXT_PUBLIC_SITES_ALLOW_DEV_TOKEN=1 (forbidden in production).
- Integration tests may DROP/TRUNCATE only disposable databases whose name ends with `_test`.
- Do not edit UI canon from here.
