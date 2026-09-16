# Production runbook

Target: `sites.worldcashbox.ru` on the WCB Hub VPS, application directory `/opt/wcb-sites`.

## Topology

- billing-nginx terminates TLS and joins `wcb-sites_edge`;
- Next.js web listens inside its container on `3051` and proxies `/backend/*` to API;
- FastAPI listens inside its container on `8000`, exposed to host loopback as `8050`;
- PostgreSQL is reachable only on the internal `data` network;
- `/etc/wcb/sites.env` is the only production secret/config file and is never committed.

## First deployment

1. Create DNS `A sites.worldcashbox.ru -> 155.212.132.213`.
2. Run `scripts/bootstrap_server_env.sh` once. It creates `/etc/wcb/sites.env` with mode `600`, a generated PostgreSQL password, and the existing server-local Office `OFFICE_JWT_SECRET`; it refuses to overwrite an existing file.
3. Sync the repository to `/opt/wcb-sites` and run `scripts/server-deploy.sh`.
4. The first run installs an HTTP-only ACME bootstrap block when no certificate exists.
5. Issue the certificate with the shared certbot webroot `/var/www/certbot`.
6. Run `scripts/refresh_billing_nginx_sites.sh` again; it switches atomically to the TLS block.
7. Grant module `sites` to the intended Office admin, sign in again, and call `POST /backend/api/v1/registry/reconcile`.

## Smoke checks

```bash
curl --fail http://127.0.0.1:8050/health/ready
curl --fail http://127.0.0.1:3051/
curl --fail https://sites.worldcashbox.ru/health/ready
curl -i https://sites.worldcashbox.ru/backend/api/v1/sites
```

The last request must return `401` without an Office cookie or Bearer token.

## Routine deploy

Push to `main`. GitHub Actions synchronizes the checkout without secrets, builds immutable commit-tagged images, runs Alembic and the idempotent seed, starts API/web, waits for readiness, and reloads billing-nginx only after `nginx -t` succeeds.

Required repository secrets: `DEPLOY_HOST`, `DEPLOY_USER`, `DEPLOY_SSH_KEY`.

## Rollback

Re-run a known-good GitHub commit after confirming whether its Alembic revision can read the current schema. Database downgrades are never automatic. The persistent PostgreSQL volume is `wcb-sites_postgres-data`.
