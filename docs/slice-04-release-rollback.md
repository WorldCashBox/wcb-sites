# Slice 04 — durable release delivery and rollback

Status: implementation brief, 2026-09-20. This slice follows the deployed
Slice 03 draft and preview path. It proves the production release protocol but
does not switch the public homepage to CMS content.

## Outcome

An Office-authorized publisher can create an immutable production release from
an exact `page.home@1` revision. Sites records the release and an outbox event
in one PostgreSQL transaction. A worker delivers the release to the real
`worldcashbox` receiver, reconciles an uncertain result, and marks success only
after an acknowledgement with the same release ID and manifest checksum.

A publisher can select an earlier compatible successful release and create a
new audited rollback release. Rollback re-applies the old immutable snapshot;
it never rewrites or deletes release history.

The target stages and activates CMS release snapshots in a dedicated directory
outside the Git checkout. The public site continues to render its current hero
and legacy runtime data until the later production-canary slice.

## Boundaries

- First target remains `org_id=wcb`, `site_key=worldcashbox`, environment
  `production`, renderer contract `worldcashbox@1`, and the existing
  `page.home@1` / `route:/` entry only.
- A release contains one exact existing revision. It never reads mutable head
  state after creation.
- Admin is the temporary publisher/rollback role. Manager remains editor only.
  Site-scoped grants are a later access-control hardening step.
- The release delivery credential is distinct from the preview credential and
  bound to the exact org/site/environment.
- No media, S3, approvals, promotions, catalog, Content Hub, new routes, new
  sections, layout changes, or public CMS cutover in this slice.
- Redis may wake a worker later, but PostgreSQL outbox state is canonical and
  sufficient for recovery.

## Runtime-data safety invariant

The release receiver and deploy procedure must not create, replace, remove, or
restore any of these legacy runtime paths:

- `data/products.json`;
- `data/promotions.json`;
- `data/articles/`.

Release storage must be an absolute path outside `/var/www/worldcashbox`, with
directory mode `0700` and snapshot files mode `0600`. The receiver writes an
immutable release file through a temporary file and atomic rename, then updates
an external active pointer atomically. It does not patch Git-tracked source or
legacy JSON. Production verification captures hashes of all three legacy data
families before and after every receiver/deploy change.

## Release envelope

```json
{
  "release_id": "uuid",
  "org_id": "wcb",
  "site_key": "worldcashbox",
  "environment": "production",
  "release_number": 1,
  "renderer_contract": "worldcashbox@1",
  "manifest_checksum": "sha256:...",
  "entries": [
    {
      "content_type": "page.home",
      "entry_key": "route:/",
      "schema_version": 1,
      "revision_id": "uuid",
      "payload_checksum": "sha256:...",
      "payload": {}
    }
  ],
  "assets": [],
  "created_at": "RFC3339 UTC"
}
```

`manifest_checksum` is the SHA-256 checksum of the canonical envelope without
the `manifest_checksum` field. The receiver recomputes entry and manifest
checksums before staging anything. The maximum request body for this first
hero-only contract is 64 KiB.

## CMS data model

- `releases`: immutable identity, tenant/site/environment sequence, status,
  complete snapshot, manifest checksum, optional `rollback_of_id`, actor and
  timestamps.
- `release_items`: exact entry/revision references included in a release.
- `outbox_events`: unique delivery key, topic, aggregate release ID, status,
  attempts, availability and lease timestamps.
- `delivery_attempts`: request ID, attempt number, result/error and timing.
- `observed_deployments`: one tenant/site/environment row containing the last
  receiver-confirmed release and checksum.

Creating a release, its item, audit event, and outbox event is one database
transaction. A failure commits none of them.

## State and delivery rules

1. Create release as `queued`; enqueue `release.deliver` with the release ID as
   idempotency key.
2. Worker claims an available event with `FOR UPDATE SKIP LOCKED` and a lease,
   records a delivery attempt, and marks the release `delivering`.
3. Receiver validates HMAC, fixed identity, contract/schema, entry checksums,
   manifest checksum and body size.
4. An identical replay of an already stored `release_id` returns the stored
   acknowledgement. The same ID with different bytes/checksum returns `409`.
5. A matching acknowledgement updates release to `succeeded`, upserts observed
   deployment, completes the outbox event and records audit.
6. Definite rejection marks the attempt failed and schedules retries after
   30 seconds, 2 minutes and 10 minutes. After the third retry the release and
   event become `failed`.
7. Network timeout after sending is `unknown`. Before re-delivery, the worker
   queries receiver deployment status. Matching observed ID/checksum completes
   success; a different observed release or confirmed absence allows an
   idempotent POST of the same release ID. If the status endpoint is
   unavailable, the worker must not blind-POST; it leaves `unknown` and
   schedules the next retry.
8. Stale leases are reclaimable. Redis loss cannot lose a queued operation.

Production topology: one `worker` container (immutable API image,
`python -m app.worker`) on compose networks `edge` + `data`, no published ports.
Readiness is `python -m app.worker --check` (config + DB + receiver status,
non-mutating). Do not hand-delete outbox rows. Public renderer stays dark.
Emergency pause stops only the worker service. Starting the worker does not
authorize receiver storage cleanup.

## Manual retry outbox history

`POST /api/v1/sites/{site_key}/releases/{release_id}/retry` is allowed only for
`failed` or `unknown` releases and requires `publish` (admin in this slice).

Manual retry does **not** reuse the previous outbox row. The failed/unknown
event remains in history. The API creates a new `OutboxEvent` with a new retry
generation and unique delivery key:

- generation 1 (initial publish/rollback): `release.deliver:{release_id}`
- generation N>=2 (manual retry): `release.deliver:{release_id}:retry:{N}`

Generation allocation is concurrent-safe under the site/release lock. The
immutable Release returns to `queued`, audit records `release.retry`, and the
whole operation is one database transaction. When the release was `unknown`,
the next worker claim still reconciles via
`GET /api/cms-release/deployment` before any POST.

## Rollback

`POST /api/v1/sites/{site_key}/releases/{release_id}/rollback` accepts a
successful compatible target release and the caller's expected currently
observed release ID. The expected value prevents silently rolling over a newer
deployment.

The operation creates a new release number and ID whose snapshot entries equal
the selected target and whose `rollback_of_id` references that target. It uses
the same outbox and acknowledgement path as publish. Existing releases remain
unchanged; the release being rolled away is not deleted or relabelled as if it
had never succeeded.

## API and UI

- `GET /api/v1/sites/{site_key}/releases` — newest first, including delivery
  state and rollback origin.
- `POST /api/v1/sites/{site_key}/releases` — exact revision ID plus expected
  observed release ID.
- `POST /api/v1/sites/{site_key}/releases/{release_id}/retry` — only failed or
  unknown immutable release.
- `POST /api/v1/sites/{site_key}/releases/{release_id}/rollback` — exact target
  plus optimistic observed-state guard.
- `GET /api/v1/sites/{site_key}/deployment` — desired and receiver-observed
  IDs/checksums, sync/drift state and observation time.

The editor shows release history and deployment state. Publish, retry, and
rollback require explicit confirmation and remain usable while draft editing
continues. `queued`, `delivering`, `unknown`, `failed`, `succeeded`, and drift
are not collapsed into a generic success message.

## Acceptance gates

- Missing/invalid Office token, non-`sites` module, manager publish, cross-org
  revision/release UUID and wrong site all fail closed.
- Concurrent release creation allocates unique monotonic site/environment
  numbers and never loses an outbox event.
- Release snapshot remains unchanged after later draft saves.
- Bad HMAC, wrong identity/environment, unsupported schema, malformed body,
  payload checksum mismatch, manifest checksum mismatch and oversized request
  do not change receiver state.
- Identical replay is idempotent; changed replay is rejected.
- Timeout-after-apply is reconciled to success without creating another
  release or applying a different snapshot.
- Rollback produces a new audited release and restores the target checksum.
- Desired/observed mismatch is visible and never reported as success.
- Migration upgrade/downgrade, tenant isolation, outbox recovery, receiver
  contract tests, API/web checks and site build pass.
- Before/after checksums for products, promotions and every article are
  identical during receiver rollout and rollback drill.
- Public homepage HTML and SEO remain unchanged in Slice 04.

## Rollout

1. Implement and test the CMS release model, API and PostgreSQL outbox locally.
2. Implement the isolated site receiver/storage/status contract in a clean
   site worktree. Do not touch the dirty primary checkout.
3. Run local contract and failure tests, including timeout-after-apply and
   rollback.
4. Deploy receiver dark: it may stage/activate external snapshots, but the
   public renderer does not read them.
5. Capture legacy JSON hashes, run ten releases/replays plus rollback, then
   compare hashes and public HTML/SEO. Operator runbook and helper script:
   [`slice-04-dark-receiver-drill.md`](./slice-04-dark-receiver-drill.md) and
   [`../scripts/slice04_dark_receiver_drill.sh`](../scripts/slice04_dark_receiver_drill.sh)
   (`CONFIRM=0` dry-run by default; live HTTP requires explicit `CONFIRM=1`).
6. Deploy CMS API/UI and the production outbox **worker** only after the dark
   receiver drill passes. Worker startup is fail-closed on release secrets and
   origin; `python -m app.worker --check` must pass against DB + receiver.
   Starting the worker is not permission to clean receiver storage. Public
   renderer remains dark. Emergency pause = stop only the `worker` service.
   Never manually delete outbox rows.

Slice 05 adds provider-neutral media and migrates promotions/media. Slice 06
is the first controlled public `site_settings@1` + `page.home@1` canary.
