# WCB Sites — agent notes (Slice 01)

- Product: independent Sites CMS modular monolith.
- Allowlist for Slice 01 work: this folder only.
- Auth: fail-closed Office JWT with `aud=sites`, `modules` contains `sites`. Legacy module id `site` is not accepted.
- Canonical DB: PostgreSQL only. No SQLite fallback in production or integration tests.
- Do not implement publish/release/outbox/media/receiver in this slice.
- UI uses Office httpOnly cookie SSO; optional in-memory dev token only when NEXT_PUBLIC_SITES_ALLOW_DEV_TOKEN=1 (forbidden in production).
- Integration tests may DROP/TRUNCATE only disposable databases whose name ends with `_test`.
- Do not edit UI canon from here.
