# Slice 05 — provider-neutral media and promotions

## Decision

Slice 05 adds tenant-scoped media, `page.home@2`, one `promotion@1` entry per
promotion, editor workflows, deterministic legacy import and dark release
delivery. It does not switch the public renderer to CMS data.

The first storage implementation is S3-compatible, with Beget S3 as the
production provider. Provider credentials and endpoint details are runtime
configuration, never content data.

## Boundaries

Included:

- private immutable originals and public immutable derived variants;
- direct upload intent/completion with checksum and image validation;
- `page.home@2` media references while retaining `page.home@1`;
- independently revisioned `promotion@1` entries with stable legacy IDs;
- atomic multi-entry releases and asset descriptors;
- a read-only, idempotent import from the legacy promotions and hero media;
- receiver validation and dark staging outside the target Git checkout.

Excluded:

- reading CMS releases from the public renderer;
- changing public HTML, metadata, SEO or image URLs;
- replacing or writing `data/promotions.json`;
- products, articles, catalog media, approvals and arbitrary files.

Slice 06 remains the first controlled public renderer cutover.

## Media contract

An asset is a stable editorial identity. A version is an immutable uploaded
original. A variant is immutable derived output from exactly one version.
Content stores `{asset_id, version_id, variant}` references, not provider URLs.

Original object keys and variant object keys are content-addressed. Originals
are private. Variants are public through the configured media base URL. Signed
upload URLs are short-lived and are never stored in PostgreSQL or release
snapshots.

Upload lifecycle:

1. A manager creates an upload intent with filename, declared media type,
   byte size and SHA-256.
2. The API returns a short-lived provider upload URL and opaque session ID.
3. The client uploads the exact bytes and completes the session.
4. Completion verifies provider metadata, size, checksum, decoded image type
   and dimensions, strips metadata and creates safe WebP variants without
   upscaling.
5. Completion is idempotent. Expired or failed sessions cannot become media
   versions.

SVG and non-image payloads are rejected. Provider responses and client MIME
claims are not trusted without decoding.

## Content contract

`page.home@2` preserves the editable text from `page.home@1` and adds hero
media references with required alt text. Existing v1 revisions and releases
remain readable and rollback-capable.

Each promotion is an entry keyed as `promotion:{legacy_id}`. Its payload keeps
the legacy ID, title, description, start/end dates, badge, product name,
explicit order and one media reference. Archive is an editorial state change;
rows and revisions are not deleted.

Release creation captures one home revision, the ordered promotion revisions
and every referenced immutable variant in one canonical snapshot. Rollback
creates a new release from the exact target snapshot. Missing, cross-tenant or
non-ready media makes release creation fail closed.

## Migration contract

Import reads but never writes the target site checkout. It records hashes for
`data/promotions.json` and every source image, uploads by content hash, and
uses deterministic entry keys. Re-running the same import creates no duplicate
assets, versions, entries or revisions. Source drift is reported and requires
an explicit new import.

The receiver accepts both Slice 04 single-entry envelopes and Slice 05
multi-entry envelopes. It validates complete asset descriptors and stages the
snapshot under external release storage. Activation changes only the dark
deployment pointer; legacy JSON and public rendering remain untouched.

## Acceptance

- PostgreSQL tenant constraints reject cross-tenant media/content references.
- Schema contracts remain immutable by version.
- Upload spoofing, oversize payloads, checksum mismatch and malformed images
  are rejected without creating a ready version.
- Releases, retries and rollbacks preserve exact entry and asset checksums.
- Import and receiver replays are idempotent.
- Legacy products, promotions and article hashes are unchanged.
- Public homepage/promotions HTML and SEO are unchanged.
- API tests, migration smoke, web checks, receiver tests and site build pass.
