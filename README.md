# WCB Sites (through Slice 05)

Isolated foundation for the Sites CMS product. It provides fail-closed Office SSO, tenant isolation, an explicit projection of the Office platform-site registry, JSON Schema validation, immutable revision flow, and the first `page.home@1` draft/preview path.

This is **not** a complete production CMS. Slice 05 provides provider-neutral
media, promotions, atomic dark release bundles and deterministic legacy import.
The public renderer still uses legacy content; CMS cutover starts in Slice 06.

## Requirements

- Python 3.12+
- Node.js 20+
- Docker (PostgreSQL 16 on host port **5434**)

## Quick start

```powershell
cd C:\Users\Dmitry\Dev\wcb\internal\platform\sites
copy .env.example .env
docker compose up -d
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
$env:PYTHONPATH = "apps\api"
alembic upgrade head
python -m app.seed
uvicorn app.main:app --reload --port 8001
```

In another terminal:

```powershell
cd C:\Users\Dmitry\Dev\wcb\internal\platform\sites\apps\web
npm install
npm run dev
```

Web UI: http://localhost:3010
API docs: http://localhost:8001/docs

### Auth (cookie SSO)

Primary browser flow uses Office httpOnly cookie `wcb_access` (same-site / forwarded via `/backend` proxy). The web app never reads the cookie in JavaScript and does not store access JWTs in `localStorage`.

Office already supports the `sites` audience/module contract. A user must still be granted the `sites` module in Office and sign in again before their token can access this API.

Optional **development-only** in-memory Bearer override:

```powershell
$env:NEXT_PUBLIC_SITES_ALLOW_DEV_TOKEN = "1"
npm run dev
```

Production build/start fails if `NEXT_PUBLIC_SITES_ALLOW_DEV_TOKEN=1`. Mint an API/dev token with `python scripts\mint_dev_token.py` (tooling only).

## Tests

**Warning:** integration tests DROP SCHEMA / TRUNCATE on a dedicated disposable database only. The database name **must** end with `_test` (default `wcb_sites_test`). Never point `SITES_TEST_DATABASE_URL` at production or the main `wcb_sites` database. Destructive reset requires an explicit harness confirmation (`SITES_TEST_ALLOW_DESTRUCTIVE_RESET=1` or the test-only guard).

```powershell
cd C:\Users\Dmitry\Dev\wcb\internal\platform\sites
docker compose up -d
.\.venv\Scripts\Activate.ps1
$env:PYTHONPATH = "apps\api"
$env:SITES_TEST_DATABASE_URL = "postgresql+psycopg://sites:sites@localhost:5434/wcb_sites_test"
$env:SITES_TEST_ALLOW_DESTRUCTIVE_RESET = "1"
# create disposable test DB once (name must end with _test):
docker compose exec -T postgres psql -U sites -d postgres -c "CREATE DATABASE wcb_sites_test" 2>$null
pytest -q
```

Web checks:

```powershell
cd apps\web
npm run lint
npm run typecheck
npm run build
```

Alembic smoke:

```powershell
$env:PYTHONPATH = "apps\api"
alembic upgrade head
alembic downgrade -1
alembic upgrade head
```

## Office registry reconciliation

Office is the source of truth for platform-site identity and metadata. An Office admin can explicitly refresh the local projection:

```http
POST /api/v1/registry/reconcile
Authorization: Bearer <office-access-token>
```

The API forwards the current Office access token to `GET {OFFICE_URL}/api/v1/platform/sites`, validates the complete tenant snapshot, and then applies it atomically. It rejects stale versions, same-version data drift, tenant mismatch, duplicate identities, mapping conflicts, and snapshots that omit an already managed site. Local unmanaged rows are reported but not deleted. Newly discovered sites receive only a `SiteRef`; content manifests remain an explicit later operation.

See [Slice 02B contract](docs/slice-02b-office-registry-reconciliation.md).

The first real-site preview is specified in [Slice 03](docs/slice-03-editor-preview.md).
The approved durable publish boundary is specified in
[Slice 04](docs/slice-04-release-rollback.md).
Media, promotion bundles and import are specified in
[Slice 05](docs/slice-05-media-promotions.md).

Production topology and rollout procedure are documented in [production runbook](docs/production-runbook.md).

## API

- `GET /health/live`
- `GET /health/ready`
- `POST /api/v1/registry/reconcile` (admin only)
- `GET /api/v1/sites`
- `GET /api/v1/sites/worldcashbox/content-types`
- `GET /api/v1/sites/worldcashbox/entries/site-settings`
- `POST /api/v1/sites/worldcashbox/entries/site-settings/revisions`
- `GET /api/v1/sites/worldcashbox/entries/home`
- `POST /api/v1/sites/worldcashbox/entries/home/revisions`
- `GET|POST /api/v1/sites/worldcashbox/entries/home-v2[/revisions]`
- `GET|POST /api/v1/sites/worldcashbox/promotions[/...]`
- `GET|POST /api/v1/sites/worldcashbox/media[/...]`
- `POST /api/v1/sites/worldcashbox/releases` (legacy `revision_id` or Slice 05 bundle)
- `GET /api/v1/sites/worldcashbox/audit`

## Deterministic legacy import

The importer requires explicit database, tenant, site and source paths. It
never writes inside the legacy checkout. Start with `--dry-run`, retain the
reported inventory, then pass that report with `--expected-inventory` to make
the write refuse source drift:

```powershell
python scripts\import_legacy_site.py `
  --database-url "$env:DATABASE_URL" --org-id wcb --site-key worldcashbox `
  --source-root C:\explicit\legacy\site `
  --hero-left public\images\hero-left.png `
  --hero-right public\images\hero-right.png `
  --actor-sub legacy-import --dry-run `
  --report C:\explicit\reports\sites-import-dry-run.json
```

Remove `--dry-run` only after review. Configure media storage through the
`MEDIA_S3_*` and `MEDIA_PUBLIC_BASE_URL` environment variables; credentials
are never accepted as command arguments or stored in the report.

## Auth

Fail-closed verification of Office access JWT:

- HS256 signature only
- issuer match
- `aud` contains `sites`
- `type=access`
- `exp` valid
- non-empty `sub` and `org_id`
- `modules` is a list containing `sites`

Token source: `Authorization: Bearer` **or** cookie `wcb_access`. Missing JWT config makes readiness false and protected routes unavailable.

## Registry configuration

- `OFFICE_URL`: Office origin only; production requires a non-local HTTPS origin.
- `OFFICE_REGISTRY_TIMEOUT_SECONDS`: upstream timeout, greater than 0 and at most 30 seconds (default `5`).
- `OFFICE_REGISTRY_MAX_BYTES`: maximum accepted registry response, 1 KiB–10 MiB (default `1048576`).
