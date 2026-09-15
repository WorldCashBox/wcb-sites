# WCB Sites (Slice 01)

Isolated foundation for the Sites CMS product. Proves fail-closed Office SSO, tenant isolation, JSON Schema validation, and immutable revision flow for `site_settings@1` only.

This is **not** production-ready CMS. Publish, preview, media, and site receivers are out of scope.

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

External blocker: Office issuer must eventually include `aud=sites` and `modules` containing `sites`. Until then, cookie tokens from current Office will be rejected by Sites API (fail-closed). Sites web is ready for the correct cookie.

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

## API (Slice 01)

- `GET /health/live`
- `GET /health/ready`
- `GET /api/v1/sites`
- `GET /api/v1/sites/worldcashbox/content-types`
- `GET /api/v1/sites/worldcashbox/entries/site-settings`
- `POST /api/v1/sites/worldcashbox/entries/site-settings/revisions`
- `GET /api/v1/sites/worldcashbox/audit`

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
