# Slice 09 — public blog cutover

Status: **live on production** (worldcashbox.ru). Verified via
`GET /api/health` → `blog_renderer: "cms"`.

## Decision

Public blog/article routes read a **pinned** `worldcashbox-blog@1` snapshot
through site `lib/cms-blog-public`, not live Sites DB and not `data/articles/`
as source of truth.

The blog release stream delivers snapshots into
`CMS_BLOG_RELEASE_STORAGE_ROOT` and never writes legacy article files. Slice 09
switches the **reader** and retires the Content Hub legacy publish writer when
mode is `cms`.

## Site environment (server-only)

| Variable | Role |
|---|---|
| `CMS_BLOG_PUBLIC_RENDER_MODE` | `legacy` \| `shadow` \| `cms` (production: `cms`) |
| `CMS_BLOG_PUBLIC_RELEASE_ID` | UUID of the release the public site serves |
| `CMS_BLOG_RELEASE_STORAGE_ROOT` | Absolute store for receive + public reader (outside Git; not nested under content or catalog storage) |
| `CMS_BLOG_RELEASE_DELIVERY_SECRET` | HMAC for `/api/cms-blog-release/*` (distinct from content/catalog/preview secrets) |

`shadow` reads the pin for health/diff paths but keeps public HTML on legacy.
`cms` serves the pin publicly and returns retired/409 on legacy Content Hub
article publish.

## Operator loops

### CMS (human)

```text
edit/import articles in Sites
  → POST .../blog/releases  (deliver to site store)
  → wait blog deployment in_sync
  → set CMS_BLOG_PUBLIC_RELEASE_ID to that release UUID + reload site
```

### Content Hub (machine)

```text
machine upsert/archive article (ARTICLE_SYNC bearer)
  → Sites auto-creates blog release (stream=blog)
  → poll GET .../blog/releases/{id} until succeeded
  → operator re-pins CMS_BLOG_PUBLIC_RELEASE_ID (not automatic)
```

Humans still use manual `POST …/blog/releases`. Machines cannot call admin
publish endpoints. Delivery never moves the public pin.

## Rollback

1. Point `CMS_BLOG_PUBLIC_RELEASE_ID` at a previous good release UUID and
   reload the site process, **or**
2. Set `CMS_BLOG_PUBLIC_RENDER_MODE=legacy` to fall back to `data/articles/`
   (emergency only).

Legacy article files remain on disk as fallback material; do not treat them as
the editorial source of truth while mode is `cms`.

## Smoke checklist (prod)

Recorded 2026-09-28:

1. `GET https://worldcashbox.ru/api/health` →
   `{"status":"ok","blog_renderer":"cms","renderer":"cms","catalog_renderer":"cms"}` ✅
2. `GET /blog` → 200; `GET /blog/54-fz-onlayn-kassa` → 200 (≈150 KiB). ✅
3. Legacy Content Hub publish: unauthenticated `POST /api/content/publish` → 401
   (auth before retirement). With session + `cms` mode the handler returns
   `409 legacy_articles_read_only` (`isCmsBlogWriteRetired`). Not probed with a
   live cookie to avoid mutating prod. ✅ code + mode confirmed
4. Site store: `GET /api/cms-blog-release/deployment` → 200,
   `release_id=20eae204-5419-451a-bb95-1250504f9d08` (observed). A newer
   delivered release does **not** become public until
   `CMS_BLOG_PUBLIC_RELEASE_ID` is updated. ✅

## Boundaries

Included: public pin reader, Content Hub write retirement in `cms`, machine
auto-release after article sync, CMS publish UI for blog stream, docs catch-up.

Excluded: auto-re-pin, deleting `data/articles/`, SEO/`site_settings`.
Article editor UI is in Sites at `/{siteKey}/blog/articles` (Slice 10); it still
does not re-pin the public site.
