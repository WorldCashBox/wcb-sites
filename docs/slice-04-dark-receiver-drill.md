# Slice 04 — dark receiver drill (ops)

Status: operator artifact for rollout step 5. **Do not run against production
from this documentation alone.** Production execution is a separate approved
ops step after code review.

Canonical acceptance lives in
[`slice-04-release-rollback.md`](./slice-04-release-rollback.md). Executable
helper: [`../scripts/slice04_dark_receiver_drill.sh`](../scripts/slice04_dark_receiver_drill.sh).

## Goal

Prove the dark CMS release receiver can stage and activate immutable
`page.home@1` snapshots without touching legacy runtime JSON or public HTML/SEO.

## Preconditions

- Receiver branch with `POST /api/cms-release/receive` and
  `GET /api/cms-release/deployment` is already deployed dark.
- `CMS_RELEASE_DELIVERY_SECRET` (≥32) and absolute `CMS_RELEASE_STORAGE_ROOT`
  outside `/var/www/worldcashbox` are set on the site VPS.
- Public homepage still renders legacy hero (renderer does not read
  `active.json`).
- You have SSH to Hub and/or site VPS; production checkout for hash capture is
  read-only for this drill.
- Sites CMS worker is **not** required for the receiver-only drill (script
  talks to the receiver HTTP API directly). Full CMS publish path is verified
  later when deploying Sites API/worker.

## Abort criteria

Stop immediately and do not continue to Sites worker deploy if any of:

- SHA-256 of `data/products.json`, `data/promotions.json`, or any file under
  `data/articles/` changes;
- public homepage HTML or SEO meta changes;
- changed-replay returns success instead of `409`;
- identical replay creates a second snapshot file;
- corrupt pointer/`active.json` is reported as empty success instead of `503`.

## Procedure

1. **Baseline hashes** on the site host (paths relative to the live checkout,
   typically `/var/www/worldcashbox`):

   ```bash
   CONFIRM=0 SITE_ROOT=/var/www/worldcashbox \
     ./scripts/slice04_dark_receiver_drill.sh baseline
   ```

   Persist the printed digest file; it is the before-state.

2. **Ten releases + replay** against the live origin (or an isolated Hub
   container that mounts a throwaway storage root). Default mode is dry-run:

   ```bash
   # Dry-run: prints planned POSTs, no network
   ./scripts/slice04_dark_receiver_drill.sh receive-cycle

   # Live (explicit). START_RELEASE_NUMBER must be greater than the active
   # receiver release_number (read from storage active.json → snapshot):
   CONFIRM=1 \
     RECEIVER_ORIGIN=https://worldcashbox.ru \
     START_RELEASE_NUMBER=<active+1> \
     CMS_RELEASE_DELIVERY_SECRET='…' \
     ./scripts/slice04_dark_receiver_drill.sh receive-cycle
   ```

   Cycle: create releases `START..START+9`, each POST once (expect 201) then
   identical replay (expect 200). After the cycle, POST the first release body
   again with different JSON bytes but the same validated envelope (expect 409
   `release_replay_conflict`).

3. **Rollback envelope**: POST a new release whose snapshot equals release #1
   (different `release_id` / `release_number`). Expect 201 then identical
   replay 200. `GET /api/cms-release/deployment` must show the new id and
   matching checksum.

4. **Compare hashes and public page**:

   ```bash
   CONFIRM=0 SITE_ROOT=/var/www/worldcashbox \
     BASELINE_FILE=/path/to/baseline.sha256 \
     ./scripts/slice04_dark_receiver_drill.sh compare
   ```

   Also fetch homepage HTML before/after (or use saved fixtures) and confirm
   `<title>`, canonical, description and hero copy are unchanged. Byte-identical
   HTML is not required: the public home may regenerate decorative particle
   positions (`left`/`top` on floating dots) per request. Abort if CMS drill
   tokens (for example `Drill`) appear in public HTML.

5. **Record result** in the deploy ticket: baseline path, digest equality,
   HTTP status matrix, homepage unchanged, operator, timestamp.

## Cleanup

- Temporary digest files under `/tmp` may be deleted after the ticket is filed.
- Do **not** delete receiver storage (`CMS_RELEASE_STORAGE_ROOT`) as part of
  cleanup; dark snapshots stay until a later controlled ops decision.
- Do **not** touch `data/products.json`, `data/promotions.json`, or
  `data/articles/`.

## After a green drill

Only then deploy Sites API/UI and the production outbox worker (rollout step 6).
Starting the worker is not permission to clean receiver storage.
