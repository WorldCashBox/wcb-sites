# Slice 06 — controlled public renderer cutover

Status: implemented in site worktree `codex/slice-06-public-cutover` (2026-09-22).
Canary deploy (`shadow` → timed `cms`) remains an operator step.

## Decision

Slice 06 makes the already delivered `worldcashbox@2` release the optional
public source for the WorldCashbox homepage hero and promotions. The cutover is
controlled by server-only runtime configuration, remains pinned to one immutable
release, and can return to the legacy renderer without changing CMS data.

The current accepted baseline is dark release `#2`
(`a025b0cf-ccda-4406-98a8-c23f4b3d8ac5`,
manifest `sha256:6f6ccc0efeb4816e9349679c3e3453b5069be16e7e99ccfdef13f5e0f910fa53`):

- one `page.home@2` entry;
- twenty-two ordered `promotion@1` entries;
- six immutable media assets;
- nineteen promotions intentionally share a placeholder media asset until new
  banners are uploaded in Sites.

`site_settings@1` is not present in the `worldcashbox@2` bundle and is not part
of this cutover. Public metadata, canonical URLs, structured data and all
non-homepage SEO remain code-owned.

## Scope

Included:

- a server-only reader for the immutable release snapshot stored outside the
  Git checkout;
- whole-request selection between legacy and CMS renderer sources;
- `page.home@2` hero text and two media references;
- `promotion@1` data for the homepage promotions block and `/promotions`;
- legacy fallback on missing, corrupt, mismatched or unavailable CMS data;
- an explicit release pin, shadow verification and timed public canary;
- emergency return to legacy without deleting releases or changing the Sites
  database;
- disabling legacy promotion writes once CMS rendering is enabled.

Excluded:

- products, categories, articles, gallery media and arbitrary files;
- changing public metadata, canonical URLs, schema markup or robots behavior;
- deleting or rewriting `data/promotions.json`;
- reading directly from the Sites API or PostgreSQL on a public request;
- exposing S3 credentials or receiver secrets to the browser;
- automatic activation of every newly delivered dark release;
- percentage-based or user-specific experiments;
- replacing the nineteen placeholder banners.

## Source selection

Production supports three server-only modes:

- `legacy` — current static hero and `data/promotions.json`; default and
  emergency rollback mode;
- `shadow` — validate and resolve the pinned CMS snapshot, record comparison
  results, but render legacy output;
- `cms` — render the pinned CMS snapshot.

Runtime configuration:

- `CMS_PUBLIC_RENDER_MODE=legacy|shadow|cms`;
- `CMS_PUBLIC_RELEASE_ID=<uuid>` for `shadow` and `cms`;
- `CMS_RELEASE_STORAGE_ROOT`, already used by the receiver.

The renderer must not follow `active.json` automatically. It reads the release
named by `CMS_PUBLIC_RELEASE_ID`, validates that the active pointer currently
matches the same release and manifest checksum, and then validates the complete
stored envelope again. A later dark release therefore cannot change public
content until an operator changes the pin.

Selection is atomic per request. The homepage must never combine a CMS hero
with legacy promotions, or the reverse. Any reader or validation failure selects
the complete legacy source and emits a structured server-side error without
secret values or snapshot payloads.

## Snapshot reader contract

The public reader reuses the receiver's storage and `worldcashbox@2` validation
rules rather than introducing a second permissive parser. It must:

1. require an absolute storage root outside the checkout;
2. reject symlinks and unsafe path traversal;
3. read the pinned immutable `releases/<release_id>.json`;
4. verify the release ID, active pointer, manifest checksum, entry checksums,
   media references and asset descriptors;
5. accept exactly one `page.home@2` entry followed by the current
   `promotion@1` entries;
6. return a typed, immutable renderer model rather than the raw envelope;
7. cache only by release ID and checksum in the server process; a pin change or
   process restart must not reuse the old model.

The public site never fetches content from `sites.worldcashbox.ru` at request
time. The receiver remains the only writer to release storage.

## Rendering mapping

### Homepage hero

`app/page.tsx` resolves one renderer model and passes hero props to `Hero`.
`Hero` keeps its current constants as the legacy model, but in CMS mode uses:

- eyebrow, both title lines, lead and supporting line;
- primary and secondary CTA labels;
- the three ordered benefits;
- resolved immutable URLs and alt text for left and right hero media.

Layout, motion, CTA destinations and visual classes do not change in this
slice.

### Promotions

The public `/api/promotions` response shape remains backward-compatible for
`News` and `/promotions`. In CMS mode it:

- returns all twenty-two promotions ordered by `payload.order`;
- preserves legacy IDs, text, dates, badge and product name;
- replaces the legacy `image` path with the resolved immutable variant URL;
- returns an empty image value for the known 1×1 placeholder descriptor so the
  existing promotion card renders its visual fallback instead of requesting a
  meaningless pixel;
- sends `Cache-Control: no-store` during the canary.

The homepage continues to apply its existing active-date filter and three-card
limit. The `/promotions` page continues to show all returned promotions and its
existing active/expired state.

When `CMS_PUBLIC_RENDER_MODE=cms`, legacy promotion admin mutation routes must
return a clear read-only/retired response and direct editors to Sites. Leaving
two writable sources would create invisible edits. Product/category admin
routes are unaffected.

## Availability and failure behavior

Public availability takes precedence over CMS freshness:

- missing environment, release file, pointer mismatch, checksum failure,
  unsupported contract or malformed payload → render all legacy content;
- an individual CMS media URL failing in the browser → preserve text and render
  the component's image fallback;
- receiver POST/GET behavior remains fail-closed and is not weakened by the
  renderer fallback;
- fallback events include mode, pinned release ID and a stable reason code, but
  never content bodies, HMAC values, S3 keys or database credentials.

The site health endpoint must expose only a non-sensitive renderer status:
`legacy`, `cms`, or `legacy_fallback`. It must not include the snapshot.

## Rollout

1. Capture the current public HTML/SEO and screenshots for `/`, `/promotions`
   and `/api/promotions`; hash legacy promotion JSON.
2. Create a dated rollback artifact for the site checkout and runtime
   configuration. A host-local copy does not survive loss of the site VPS disk.
3. Deploy the reader and renderer changes with mode `legacy`; verify public
   output is unchanged.
4. Set the release pin to dark release `#2` and mode `shadow`; verify the
   snapshot resolves to 23 entries and 6 assets while legacy output remains
   byte/semantically equivalent where deterministic.
5. Run browser checks at mobile and desktop widths, API contract checks, media
   URL probes and structured fallback tests.
6. Switch to `cms` for a timed whole-origin canary. Monitor health, 5xx,
   client-side errors, lead submission and promotion media failures.
7. If acceptance remains green, keep `cms`. Otherwise switch mode back to
   `legacy` and restart the site process; do not mutate release storage or CMS
   releases during emergency rollback.

A CMS content rollback is separate: publish a new higher-numbered rollback
release from Sites, deliver it dark, verify it, then update the public pin.

## Acceptance

- pinned release ID and manifest checksum match the receiver's observed
  deployment;
- snapshot resolves exactly 23 entries and 6 deduplicated assets;
- homepage hero text and real hero media match the imported source;
- `/api/promotions` returns twenty-two stable IDs in configured order;
- all legacy promotion text fields match the source;
- three real promotion variants return HTTP 200 with expected content types;
- nineteen placeholder-backed promotions render the card fallback without
  broken-image requests;
- homepage and `/promotions` render at mobile and desktop widths without layout
  regressions;
- title, description, canonical, robots, structured data and non-CMS routes are
  unchanged;
- products, articles and legacy promotion JSON hashes are unchanged;
- unauthenticated public requests never receive raw release snapshots,
  credentials or server filesystem paths;
- corrupt/missing/pointer-mismatched snapshots fall back atomically to legacy;
- `legacy` mode is verified after a real rollback drill;
- IPv4 and IPv6 public listeners, site health, receiver health and persistence
  across a process restart are checked.

## Required tests

- unit tests for pin validation, typed mapping, ordering and placeholder mapping;
- receiver/storage tests proving the reader cannot bypass envelope validation;
- corruption, symlink, stale pointer and unsupported-contract fallback tests;
- route tests for legacy, shadow, CMS and legacy-admin read-only behavior;
- renderer isolation tests updated to permit only the dedicated read adapter;
- production build and existing CMS receiver suite;
- browser smoke for `/` and `/promotions` at mobile and desktop sizes;
- before/after HTML and SEO comparison;
- deploy in `legacy`, shadow check, timed CMS canary and tested return to
  `legacy`.

## Follow-up

After Slice 06:

- editors replace the shared placeholder with individual banners in Sites and
  publish a new dark release;
- an operator verifies and pins that release;
- later slices may add code-owned SEO/site settings, products, articles or
  additional page schemas. Each requires its own versioned renderer contract.
