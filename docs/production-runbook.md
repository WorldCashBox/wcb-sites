# Production runbook

Target: `sites.worldcashbox.ru` on the WCB Hub VPS, application directory `/opt/wcb-sites`.

## Topology

- billing-nginx terminates TLS and joins `wcb-sites_edge`;
- Next.js web listens inside its container on `3051` and proxies `/backend/*` to API;
- FastAPI listens inside its container on `8000`, exposed to host loopback as `8050`;
- release outbox `worker` runs the same immutable API image with `python -m app.worker`,
  no host ports, joined to `edge` (HTTPS egress to the receiver) and `data` (PostgreSQL);
- PostgreSQL is reachable only on the internal `data` network;
- `/etc/wcb/sites.env` is the only production secret/config file and is never committed;
- public `worldcashbox.ru` serves pinned CMS releases for home, catalog, and
  blog (`renderer` / `catalog_renderer` / `blog_renderer` = `cms`); it does not
  read live Sites DB at request time.

## Release worker readiness

Worker configuration is fail-closed. Missing/short release secret, a secret equal to
the preview secret, an unsafe `RELEASE_SITE_ORIGIN`, or a lease shorter than
`ceil(2 * RELEASE_DELIVERY_TIMEOUT_SECONDS) + 5` refuse startup with a non-zero
exit before any polling loop. Secrets are never logged.

`RELEASE_DELIVERY_SECRET` is required in `compose.production.yml`
(`${RELEASE_DELIVERY_SECRET:?set RELEASE_DELIVERY_SECRET}`); compose config fails
closed when it is unset or empty.

## Slice 05 media configuration

The API alone receives `MEDIA_S3_ACCESS_KEY_ID` and
`MEDIA_S3_SECRET_ACCESS_KEY`; the worker, web, migrate and seed containers do
not. Configure the S3-compatible endpoint, region, bucket and HTTPS
`MEDIA_PUBLIC_BASE_URL` in `/etc/wcb/sites.env` before deploying Slice 05.
The bucket policy must keep `originals/` private and expose only immutable
`variants/` objects through the public base URL. Compose fails closed when
required media settings are absent.

Before the first import, create a dated PostgreSQL backup plus a source hash
inventory and verify both. A backup stored only on this VPS does not survive
loss of the host disk; copy the rollback artifact to independent storage.
Run `scripts/import_legacy_site.py --dry-run` first and keep its report outside
the public site checkout. Missing hero images remain a hard blocker. Missing
promotion banner files also fail closed by default. Pass
`--placeholder-missing-media` when lost banners are an accepted editorial gap:
those promotions are imported with a shared 1x1 placeholder media asset (legacy
`image` paths stay intact) and listed under `placeholder_promotions` in the
report. Replace the placeholder later in the CMS.

Non-mutating probe:

```bash
docker compose --env-file /etc/wcb/sites.env -f /opt/wcb-sites/compose.production.yml \
  run --rm --no-deps worker python -m app.worker --check
```

`--check` validates runtime config, runs `SELECT 1` against PostgreSQL, and calls
`GET /api/cms-release/deployment` on the receiver. It does not claim outbox work
and does not mutate `releases`, `outbox_events`, `delivery_attempts`,
`observed_deployments`, or audit tables. Exit `0` only when DB and receiver are
ready. Docker healthcheck uses the same command; the worker is healthy only when
both DB and receiver answer. Healthcheck timing covers the full allowed
`RELEASE_DELIVERY_TIMEOUT_SECONDS` range (max 60s): probe timeout 75s, interval 90s,
start_period 90s.

Logs:

```bash
docker compose --env-file /etc/wcb/sites.env -f /opt/wcb-sites/compose.production.yml \
  logs --tail=200 worker
```

## Safe stop and restart

Graceful stop finishes the in-flight iteration (`stop_grace_period: 135s`):

```bash
docker compose --env-file /etc/wcb/sites.env -f /opt/wcb-sites/compose.production.yml \
  stop worker
docker compose --env-file /etc/wcb/sites.env -f /opt/wcb-sites/compose.production.yml \
  up -d worker
```

Emergency pause of production delivery: stop **only** the worker service. Leave
API, web, and PostgreSQL running. Do not delete outbox rows by hand. Do not
treat starting the worker as permission to clean receiver storage on
`worldcashbox.ru`.

## Outbox recovery

| State | Action |
|-------|--------|
| `pending` / available | Worker claims with `FOR UPDATE SKIP LOCKED` when running |
| `claimed` with expired lease | Another worker iteration reclaims the lease |
| `unknown` | Next claim reconciles via receiver deployment status before any POST |
| `failed` | Use Office `POST .../releases/{id}/retry` (new outbox generation) |

Never manually `DELETE` from `outbox_events` or related delivery tables to “unstick”
a release. Prefer retry API or lease expiry.

## First deployment

1. Create DNS `A sites.worldcashbox.ru -> 155.212.132.213`.
2. Run `scripts/bootstrap_server_env.sh` once. It creates `/etc/wcb/sites.env` with mode `600`, a generated PostgreSQL password, and the existing server-local Office `OFFICE_JWT_SECRET`; it refuses to overwrite an existing file.
3. Add distinct server-only `RELEASE_DELIVERY_SECRET` (≥32 chars, not equal to `PREVIEW_DELIVERY_SECRET`) and the Slice 05 media settings before enabling the worker/API.
4. Sync the repository to `/opt/wcb-sites` and run `scripts/server-deploy.sh`.
5. The first run installs an HTTP-only ACME bootstrap block when no certificate exists.
6. Issue the certificate with the shared certbot webroot `/var/www/certbot`.
7. Run `scripts/refresh_billing_nginx_sites.sh` again; it switches atomically to the TLS block.
8. Grant module `sites` to the intended Office admin, sign in again, and call `POST /backend/api/v1/registry/reconcile`.

## Dark receiver drill (before enabling worker delivery)

Before treating production worker delivery as proven, run the Slice 04 dark
receiver drill against the site receiver (legacy JSON hashes, ten
receive/replay cycles, rollback, homepage HTML/SEO unchanged). See
[`slice-04-dark-receiver-drill.md`](./slice-04-dark-receiver-drill.md) and
`scripts/slice04_dark_receiver_drill.sh`. Default is dry-run; live mutations
require `CONFIRM=1`. Do not delete receiver storage as cleanup.

## Smoke checks

```bash
curl --fail http://127.0.0.1:8050/health/ready
curl --fail http://127.0.0.1:3051/
curl --fail https://sites.worldcashbox.ru/health/ready
curl -i https://sites.worldcashbox.ru/backend/api/v1/sites
docker compose --env-file /etc/wcb/sites.env -f /opt/wcb-sites/compose.production.yml \
  exec -T worker python -m app.worker --check
```

The sites API request must return `401` without an Office cookie or Bearer token.
Worker `--check` must exit `0`.

## Routine deploy

Push to `main`. GitHub Actions synchronizes the checkout without secrets, builds immutable commit-tagged images, runs Alembic and the idempotent seed, runs a one-shot worker preflight (`python -m app.worker --check`) before `up -d`, starts API/web/worker only after preflight succeeds, waits for API, web, and **healthy worker**, stops the worker (and exits non-zero without printing `Done`) if it stays unhealthy, and reloads billing-nginx only after `nginx -t` succeeds. Deploy exits non-zero and does not print `Done` if preflight fails or the worker is unhealthy. It never drops the database/volume/outbox, never auto-downgrades Alembic, and never runs a global Docker prune.

Required repository secrets: `DEPLOY_HOST`, `DEPLOY_USER`, `DEPLOY_SSH_KEY`.

## Rollback

Re-run a known-good GitHub commit after confirming whether its Alembic revision can read the current schema. Database downgrades are never automatic. The persistent PostgreSQL volume is `wcb-sites_postgres-data`.
