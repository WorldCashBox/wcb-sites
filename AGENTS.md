# WCB Sites — agent notes (through Slice 12)

- Product: independent Sites CMS modular monolith.
- Auth: fail-closed Office JWT with `aud=sites`, `modules` contains `sites`. Legacy module id `site` is not accepted.
- Canonical DB: PostgreSQL only. No SQLite fallback in production or integration tests.
- Office owns the platform site registry. Sites keeps only a tenant-scoped projection reconciled explicitly through `POST /api/v1/registry/reconcile` by an admin.
- A registry row may create/adopt/update `SiteRef` metadata, but must not synthesize content manifests or entries.
- Slice 04–06: content release stream `worldcashbox@1`/`@2`, media import,
  dark then public homepage cutover via site `lib/cms-public`.
- Slice 07: dark catalog stream `catalog` / `worldcashbox-catalog@1`
  (taxonomy + products). Outbox topic stays `release.deliver`; worker routes
  by `release.stream`. Catalog receiver never writes `products.json` /
  `categories.json`.
- Slice 08: public catalog cutover is **live** (`CMS_CATALOG_PUBLIC_RENDER_MODE=cms`
  + pinned `CMS_CATALOG_PUBLIC_RELEASE_ID` on worldcashbox). Delivering a catalog
  release updates the site store; the public site keeps reading the pin until
  operators re-pin. See `docs/slice-08-catalog-public-cutover.md`.
- Slice 09: blog stream `blog` / `worldcashbox-blog@1` (article@1 + machine
  Content Hub sync). Public cutover is **live** (`CMS_BLOG_PUBLIC_RENDER_MODE=cms`
  + pinned `CMS_BLOG_PUBLIC_RELEASE_ID`). Blog receiver never writes
  `data/articles/`. Machine upsert/archive may auto-create a blog release;
  humans publish via `POST …/blog/releases`. Neither path re-pins the public
  site. See `docs/slice-09-blog-public-cutover.md`.
- Slice 10: CMS article editor at `/{siteKey}/blog/articles` (list + structured
  sections + archive). Sticky save uses `POST …/articles/upsert`; publish uses
  blog stream. Public pin still operator-owned.
- Slice 11: article draft preview via `POST …/articles/{slug}/previews` → same
  HMAC preview store as home (`worldcashbox-blog@1`, route `/blog/{slug}`).
  Does not touch `CMS_BLOG_PUBLIC_RELEASE_ID`. See `docs/preview-contract-v1.md`.
- Slice 12: managers choose which catalog products enter public releases.
  Selection is separate from archive; existing entries stay selected during
  migration, manually created products and new SBIS upserts start hidden, and
  releases include only selected products. Delivery and the public catalog pin
  remain operator-owned.
  See `docs/slice-12-catalog-selection.md`.
- Release storage must stay outside the target Git checkout and must never
  write or remove legacy products, promotions, or article JSON.
- UI uses Office httpOnly cookie SSO; optional in-memory dev token only when NEXT_PUBLIC_SITES_ALLOW_DEV_TOKEN=1 (forbidden in production).
- Web chrome is shared via `@wcb/ui` (`shell.css` + mirrored `src/components/wcb-shell`). Do not fork sidebar/topbar. After editing canon: `python scripts/sync_consumers.py` from `internal/platform/ui`, then commit Sites vendor + wcb-shell mirror.
- Integration tests may DROP/TRUNCATE only disposable databases whose name ends with `_test`.
- Do not edit UI canon from here.

## Сервер и деплой

Любые действия на сервере, деплой, бэкапы, ключи и секреты — только по правилам хаба `WorldCashBox/wcb-hub` (локально `Dev/wcb`: `.worldcash/AGENTS.md`, `.worldcash/infra/`, навык `.cursor/skills/wcb-infra`). Если хаба рядом нет — остановись и запроси доступ у владельца, не действуй по догадке.

1. Сначала посмотреть и сделать копию, потом менять.
2. Приложения не под root; порты и базы только на `127.0.0.1`.
3. Секреты не печатать и не коммитить.
4. После себя не оставлять временных файлов на сервере.
5. Каждое изменение сервера — запись в `changelog` хаба (`.worldcash/infra/changelog/`).
