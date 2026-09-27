# WorldCashbox preview wire contract v1 (+ blog)

Status: production receiver is live for hero (`page.home@2` → `worldcashbox@2`)
and article drafts (`article@1` → `worldcashbox-blog@1`). Legacy home `@1`
text-only snapshots remain readable until expiry. This is not a publish or
release contract and never moves public pins.

## Flow

1. The editor saves a revision, then requests preview using its immutable ID.
2. Sites probes `GET /api/cms-preview/receive` at the fixed preview origin for
   the site's 40-hex renderer build. If unavailable, no snapshot is created.
3. Sites stores a tenant-scoped snapshot with `preview_id`, `revision_id`,
   `org_id=wcb`, `site_key=worldcashbox`, `environment=preview`, baseline,
   expiry and SHA-256 checksums. Baseline is
   `{renderer_build, non_editorial_slots: "site-local-live"}`. Contracts:
   - home: `POST …/previews` → `renderer_contract=worldcashbox@2`, `route=/`,
     payload `{ hero }` with resolved media URLs;
   - article: `POST …/articles/{slug}/previews` →
     `renderer_contract=worldcashbox-blog@1`, `route=/blog/{slug}`,
     payload `{ article }` as `article@1` (URL strings as stored).
   The snapshot row is never edited through the API. Retry delivery uses
   `POST …/previews/{id}/deliver` for either contract.
4. Sites POSTs canonical UTF-8 JSON to `/api/cms-preview/receive` with
   `X-WCB-Preview-Signature: sha256=<HMAC-SHA256(raw body)>`. The site checks
   HMAC, audience, exact schema, both checksums, build, **256-KiB** limit and
   ten-minute expiry before atomically writing an immutable file outside Git.
   Same-ID/same-body retry returns replay acknowledgement; changed replay is
   rejected. Sites accepts success only with matching ID and payload checksum.
5. A signed URL has the token in its fragment, never in the HTTP request path
   or query. The preview page exchanges it through a bounded POST for an
   HttpOnly, Secure, path-scoped cookie and removes the fragment from browser
   history. The page verifies expiry, audience, build and stored snapshot,
   then renders the site's real hero with only the text fields substituted.
6. Preview responses are `noindex, nofollow, noarchive`, `private, no-store`,
   `no-referrer`. The site suppresses analytics on the preview route and shows
   a visible banner. The public `/` keeps its static hero source and metadata.

If delivery times out, Sites reports `unknown`, never a URL; the editor may
retry the **same** preview ID. Explicit rejection is `failed`. On expiry a new
snapshot must be created. A site deploy that changes renderer build invalidates
old snapshots; Sites must probe again.

## Required deployment configuration

- Both services: the same generated, server-only
  `CMS_PREVIEW_DELIVERY_SECRET` / `PREVIEW_DELIVERY_SECRET` (minimum 32
  characters). Never place it in Git, client JavaScript or logs.
- Site: `CMS_PREVIEW_RENDERER_BUILD` must equal the deployed site commit SHA;
  `CMS_PREVIEW_STORE_DIR` must be absolute, writable only by the app and outside
  the Git checkout. Do not use a directory wiped by deployment.
- Sites: `PREVIEW_SITE_ORIGIN=https://worldcashbox.ru`; only that HTTPS origin
  is permitted in production. Site must be deployed/configured first, then
  Sites. The receiver remains unavailable until all three site settings exist.

## Pre-deploy gates still open

- Dedicated production configuration and secret distribution; no values in Git.
- Public-site server has local tracked/untracked runtime state. Inventory,
  backup and rollback are required before its `git reset --hard` deploy script
  can be trusted not to lose data.
- The site repository already contains plaintext credentials in tracked
  deployment configuration. Rotate/externalize them before a public-site
  deployment; do not copy values into reports.
- Authenticated real-browser check from Sites through the production receiver,
  desktop/mobile parity, public HTML/SEO diff and rollback smoke.
