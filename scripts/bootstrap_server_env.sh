#!/usr/bin/env bash
set -euo pipefail

ENV_FILE="${SITES_ENV_FILE:-/etc/wcb/sites.env}"
OFFICE_ENV_FILE="${OFFICE_ENV_FILE:-/opt/wcb-office/.env}"

if [[ -e "$ENV_FILE" ]]; then
  echo "Refusing to overwrite existing $ENV_FILE" >&2
  exit 1
fi
if [[ ! -f "$OFFICE_ENV_FILE" ]]; then
  echo "Missing Office env file: $OFFICE_ENV_FILE" >&2
  exit 1
fi

OFFICE_SECRET="$(sed -n 's/^OFFICE_JWT_SECRET=//p' "$OFFICE_ENV_FILE" | head -n 1)"
if [[ -z "$OFFICE_SECRET" ]]; then
  echo "OFFICE_JWT_SECRET is absent in $OFFICE_ENV_FILE" >&2
  exit 1
fi

POSTGRES_SECRET="$(openssl rand -hex 24)"
install -d -m 700 "$(dirname "$ENV_FILE")"
TEMP_FILE="$(mktemp "${ENV_FILE}.tmp.XXXXXX")"
trap 'rm -f "$TEMP_FILE"' EXIT
umask 077
cat >"$TEMP_FILE" <<EOF
SITES_IMAGE_TAG=bootstrap
SITES_API_PORT=8050
SITES_WEB_PORT=3051
SITES_API_WORKERS=2
POSTGRES_DB=wcb_sites
POSTGRES_USER=sites
POSTGRES_PASSWORD=${POSTGRES_SECRET}
SITES_DATABASE_URL=postgresql+psycopg://sites:${POSTGRES_SECRET}@postgres:5432/wcb_sites
OFFICE_JWT_SECRET=${OFFICE_SECRET}
OFFICE_JWT_ISSUER=https://office.worldcashbox.ru
OFFICE_URL=https://office.worldcashbox.ru
OFFICE_REGISTRY_TIMEOUT_SECONDS=5
OFFICE_REGISTRY_MAX_BYTES=1048576
SITES_WEB_ORIGIN=https://sites.worldcashbox.ru
EOF
chmod 600 "$TEMP_FILE"
mv "$TEMP_FILE" "$ENV_FILE"
trap - EXIT
echo "Created $ENV_FILE with mode 600"
