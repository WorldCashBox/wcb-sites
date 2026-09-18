# Slice 03 — first editorial path and site preview

Status: implementation brief, 2026-09-16. This slice follows the deployed
Slice 02B registry projection. It does not publish to the public site.

## Outcome

An Office-authorized editor can change the existing homepage hero copy in
Sites, save an immutable draft revision, and open a ten-minute preview rendered
by the real `worldcashbox` site. The production page remains unchanged. The
existing `site_settings@1` form stays operational.

This is the first vertical step toward the PRD's first-scope editing of text,
photos and SEO across all existing public routes. It is **not** a claim that
those routes or media upload are complete.

## Boundaries

- Office owns identity, tenant, entitlements and the site registry; Sites owns
  drafts and previews; `worldcashbox` owns its renderer and layout.
- First target is only `org_id=wcb`, `site_key=worldcashbox`, route `/`, hero
  text fields currently rendered by `Hero.tsx`. Do not add/remove/reorder
  sections, routes, components or CTA destinations in this slice.
- Use a fixed `page.home@1` route manifest with stable field/section keys and
  `entry_key=route:/`. Initial payload must be extracted from the current site
  checkout and reviewed against the rendered production page; no AI rewriting.
- A draft revision is not a release. Saving or previewing must never change
  the production snapshot, site data files, cache key or public SEO.
- No media upload, S3, approvals, publish/rollback, catalog, promotions,
  Content Hub or other sites in this slice. Those remain required for the
  agreed first product scope, in subsequent vertical slices.

## Initial homepage hero field map

Source: `internal/sites/worldcashbox/components/Hero.tsx` at the current
checkout. These are baseline values to compare with the rendered site before
seeding; they are not a production import by themselves.

| Stable field | Current value | Edit rule |
|---|---|---|
| `hero.eyebrow` | `Инновационные решения для бизнеса` | text |
| `hero.title_line_1` | `Кассовое оборудование` | text; retain first styled line |
| `hero.title_line_2` | `и POS-системы` | text; retain second styled line |
| `hero.lead` | `Продажа и настройка во Владивостоке — от подбора до интеграции под ключ` | text |
| `hero.supporting_line` | `Индивидуальный подход • Полная интеграция • Техническая поддержка` | text |
| `hero.primary_cta_label` | `Получить консультацию` | label only; action stays `openAssistant(true)` |
| `hero.secondary_cta_label` | `Смотреть каталог` | label only; target stays `/catalog` |
| `hero.benefits[0..2].text` | existing three fixed benefit strings | text only; keys/order locked |

Hero background image paths and alt text stay fixed until the media slice;
they must not be represented as editable URLs in this first form. The existing
responsive order, animation, styles and button actions stay in code.

## Contract

1. Store the `page.home@1` schema and UI hints as versioned, allowlisted
   manifest data. The route, section keys/order, renderer contract, and
   field types are server-validated. Text fields have explicit length limits;
   CTA target and media references are read-only for this first path.
2. Add tenant-scoped entry read and revision create for `route:/`, reusing the
   existing optimistic `base_revision_id` / `409 revision_conflict` pattern.
   Revisions are immutable and audited. No arbitrary content-type or entry
   creation endpoint is exposed by this slice.
3. `POST /api/v1/sites/worldcashbox/previews` accepts an exact revision ID,
   not mutable form state. It creates an immutable preview snapshot containing
   the selected hero revision, renderer-build baseline reference and SHA-256
   checksums. A later draft does not change an existing preview. For this
   hero-only slice, non-editorial slots are explicitly `site-local-live`:
   they use the site's current local data, not a frozen whole-page snapshot.
   Full-page immutability requires the later release/data snapshot slice.
4. Preview delivery to the target site uses a machine credential bound to
   `(org_id, site_key, environment=preview)`. The receiver verifies audience,
   schema/manifest version, checksums and size limits before atomic staging.
   Idempotent replay of one preview ID returns the same acknowledgement.
5. The editor receives a short-lived, signed, audience-bound preview URL.
   The token is in the URL fragment and exchanged for a short-lived HttpOnly
   cookie before rendering; preview analytics are suppressed. The site accepts
   it only for the immutable preview ID, does not place it
   into a production cache, and renders a visible `Предпросмотр` banner plus
   `noindex, nofollow` and `Cache-Control: private, no-store`. Invalid,
   expired or cross-site tokens fail closed. The token is not stored in
   localStorage or logged.
6. Site-side fallback is explicit: the public `/` continues to render its
   current local content until a later release/cutover. Preview cannot mutate
   that fallback. The editor labels the selected revision and expiry time.

## Implementation order

1. Lock a field map from current `Hero.tsx` values to `page.home@1`; capture
   baseline screenshots and SEO text for desktop/mobile before site edits.
2. Implement schema, seed/migration, API and tests in `internal/platform/sites`.
3. Implement receiver and preview-only rendering in an isolated, clean
   checkout of `internal/sites/worldcashbox`; preserve unrelated dirty work.
4. Connect the Sites editor to create/open preview. Check authenticated and
   unauthorized flows in a real browser.
5. Deploy only after local integration passes; verify a draft is visible in
   preview while the public homepage HTML and SEO remain unchanged.

## Acceptance gates

- Same-org editor can save, list and preview; cross-org and missing `sites`
  module cannot. Preview ID/revision ID from another org is inaccessible.
- Two editors saving from the same base yield one success and one `409`.
- Tampered payload, unsupported manifest, wrong site/audience, expired URL,
  replay with changed checksum and oversized snapshot fail without changing
  the target's active preview or public content.
- Preview URL is non-indexable and private/no-store; production route keeps
  its previous HTML, metadata and media before and after preview.
- Site outage or delivery timeout produces a visible failed/unknown preview
  state, never a false success. Retry is idempotent.
- Browser screenshots at desktop and mobile widths show that the preview uses
  the site's actual hero component, not a CMS-side imitation.
- DB migration upgrade/downgrade, API integration suite, site build/lint,
  receiver tests and production smoke all pass. No unrelated dirty files are
  included in commits.

## Following slices needed for the agreed first product scope

After this path: durable release/outbox/acknowledgement/rollback; provider-
neutral Beget S3 media with immutable versions and safe variants; homepage
media/SEO and all remaining fixed route families in migration batches. Each
batch needs source backup, field map, visual/SEO parity, preview, canary and
rollback evidence. “All pages editable” is accepted only after the 38-route
inventory is reconciled, not when the first hero form works.
