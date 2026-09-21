#!/usr/bin/env bash
set -euo pipefail

APP_DIR="${APP_DIR:-/opt/wcb-sites}"
ENV_FILE="${SITES_ENV_FILE:-/etc/wcb/sites.env}"
COMPOSE=(docker compose --env-file "$ENV_FILE" -f "$APP_DIR/compose.production.yml")

cd "$APP_DIR"

if [[ ! -f "$ENV_FILE" ]]; then
  echo "Missing env file: $ENV_FILE" >&2
  echo "Create it from deploy/production.env.example without committing secrets." >&2
  exit 1
fi

TAG="${GITHUB_SHA:-$(date +%Y%m%d%H%M%S)}"
TAG="${TAG:0:12}"
export SITES_IMAGE_TAG="$TAG"
if grep -q '^SITES_IMAGE_TAG=' "$ENV_FILE"; then
  sed -i "s/^SITES_IMAGE_TAG=.*/SITES_IMAGE_TAG=${TAG}/" "$ENV_FILE"
else
  printf '\nSITES_IMAGE_TAG=%s\n' "$TAG" >>"$ENV_FILE"
fi

echo "==> Validate compose"
"${COMPOSE[@]}" config --quiet

echo "==> Build images"
"${COMPOSE[@]}" build

echo "==> Migrate and seed"
"${COMPOSE[@]}" run --rm migrate
"${COMPOSE[@]}" run --rm --no-deps seed

# One-shot preflight of the newly built worker image before replacing running
# services. Same compose environment and networks; no host ports; --check never
# claims outbox work.
echo "==> Preflight worker image"
if ! "${COMPOSE[@]}" run --rm --no-deps worker python -m app.worker --check; then
  echo "Worker preflight failed; refusing to start api/web/worker" >&2
  exit 1
fi

echo "==> Start API, web and worker"
"${COMPOSE[@]}" up -d api web worker

echo "==> Wait for readiness"
for _ in $(seq 1 60); do
  if curl --fail --silent "http://127.0.0.1:${SITES_API_PORT:-8050}/health/ready" >/dev/null; then
    break
  fi
  sleep 2
done
curl --fail --silent "http://127.0.0.1:${SITES_API_PORT:-8050}/health/live" >/dev/null
curl --fail --silent "http://127.0.0.1:${SITES_API_PORT:-8050}/health/ready" >/dev/null
for _ in $(seq 1 60); do
  if curl --fail --silent "http://127.0.0.1:${SITES_WEB_PORT:-3051}/" >/dev/null; then
    break
  fi
  sleep 2
done
curl --fail --silent "http://127.0.0.1:${SITES_WEB_PORT:-3051}/" >/dev/null

# start_period (90s) + first health probe timeout (75s) + margin ⇒ ≥240s
echo "==> Wait for worker healthy"
worker_healthy=0
for _ in $(seq 1 120); do
  cid="$("${COMPOSE[@]}" ps -q worker 2>/dev/null || true)"
  if [[ -n "${cid}" ]]; then
    status="$(docker inspect -f '{{if .State.Health}}{{.State.Health.Status}}{{else}}starting{{end}}' "${cid}" 2>/dev/null || true)"
    if [[ "${status}" == "healthy" ]]; then
      worker_healthy=1
      break
    fi
  fi
  sleep 2
done
if [[ "${worker_healthy}" -ne 1 ]]; then
  echo "Worker did not become healthy; stopping worker to avoid restart loop" >&2
  "${COMPOSE[@]}" stop worker >/dev/null 2>&1 || true
  "${COMPOSE[@]}" ps worker >&2 || true
  exit 1
fi

echo "==> Refresh reverse proxy"
bash "$APP_DIR/scripts/refresh_billing_nginx_sites.sh"

echo "==> Done"
"${COMPOSE[@]}" ps
