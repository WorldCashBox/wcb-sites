#!/usr/bin/env bash
set -Eeuo pipefail
sha=${1:?release SHA required}
[[ $sha =~ ^[0-9a-f]{40}$ ]]
release=/tmp/sites-release-$sha
app=/opt/wcb-sites
backup=/root/backups/sites-deploy-$(date -u +%Y%m%dT%H%M%SZ)-${sha:0:8}
test -s "$release/compose.production.yml"
exec 9>/run/lock/wcb-sites-deploy.lock
flock -n 9 || { echo 'another deploy is running' >&2; exit 1; }
trap 'rm -rf -- "$release"' EXIT
umask 077
mkdir -m 700 "$backup"
cp -a "$app/compose.production.yml" "$backup/compose.production.yml"
cp -a "$app/web" "$backup/web"
docker inspect wcb-sites-api-1 --format '{{.Image}}' > "$backup/api.image"
docker inspect wcb-sites-worker-1 --format '{{.Image}}' > "$backup/worker.image"
docker save $(sort -u "$backup/api.image" "$backup/worker.image") | gzip > "$backup/images.tar.gz"
gzip -t "$backup/images.tar.gz"
docker exec wcb-sites-postgres-1 pg_dump -U sites -Fc wcb_sites > "$backup/database.dump"
test -s "$backup/database.dump"
docker exec -i wcb-sites-postgres-1 pg_restore -l < "$backup/database.dump" > /dev/null
candidate_compose=(docker compose --env-file /etc/wcb/sites.env -f "$release/compose.production.yml")
"${candidate_compose[@]}" config --quiet
mkdir "$release/web"
tar xzf "$release/sites-web.tar.gz" -C "$release/web"
test -s "$release/web/server.js"
test -d "$release/web/.next/static"
gzip -dc "$release/sites-image.tar.gz" | docker load
cd "$app"
# Install the versioned Compose file after the pre-change backup and validation.
install -m 0644 "$release/compose.production.yml" "$app/compose.production.yml.new"
mv -f "$app/compose.production.yml.new" "$app/compose.production.yml"
# Update only the four API-family image references, leaving the PM2 web service alone.
python3 - "$app/compose.production.yml" "$sha" <<'PY'
import pathlib, re, sys
p = pathlib.Path(sys.argv[1]); s = p.read_text()
s, n = re.subn(r'(?m)^(\s+image: )(?:wcb-sites-api|sites-release):[^\s]+[ \t]*$', lambda m: m.group(1) + 'sites-release:' + sys.argv[2], s)
if n != 4:
    raise SystemExit(f'expected 4 API image references, found {n}')
p.write_text(s)
PY
compose=(docker compose --env-file /etc/wcb/sites.env -f "$app/compose.production.yml")
"${compose[@]}" config --quiet
# Check the production request routes before replacing the running API.
"${compose[@]}" run --rm --no-deps -T api python - <<'PYINTAKE'
from app.config import get_settings
from app.integrations.office_requests import enabled, _call
from fastapi import HTTPException
s = get_settings()
for site in ("evobox", "worldcashbox"):
    token = s.office_request_tokens.get("wcb", {}).get(site, "")
    if not enabled(s, "wcb", site) or len(token.strip()) < 32 or not s.site_ingest_tokens.get("wcb", {}).get(site):
        raise SystemExit("Missing request route: " + site)
    try:
        _call(s, token, "POST", "ingest/" + site, headers={"X-Request-Org": "wcb"}, json={})
    except HTTPException as error:
        if error.status_code != 422:
            raise SystemExit("Office intake unavailable: " + site) from None
    else:
        raise SystemExit("Expected empty body rejection: " + site)
    print("Office request route verified:", site)
PYINTAKE
"${compose[@]}" run --rm --no-deps migrate
"${compose[@]}" run --rm --no-deps worker python -m app.worker --check
"${compose[@]}" up -d --no-deps --force-recreate api worker
for attempt in {1..60}; do
  if curl -fsS http://127.0.0.1:8050/health/ready >/dev/null; then break; fi
  sleep 2
done
curl -fsS http://127.0.0.1:8050/health/ready >/dev/null
for attempt in {1..120}; do
  state=$(docker inspect wcb-sites-worker-1 --format '{{.State.Health.Status}}')
  [[ $state == healthy ]] && break
  sleep 2
done
[[ $state == healthy ]]
chown -R root:root "$release/web"
# Preserve the existing directory for PM2's configured working directory.
cp -a "$release/web/." "$app/web/"
wcb-pm2 wcb-cms restart wcb-sites-web
for attempt in {1..30}; do
  if curl -fsS -o /dev/null http://127.0.0.1:3051/; then break; fi
  sleep 2
done
curl -fsS -o /dev/null http://127.0.0.1:3051/
curl -fsS https://sites.worldcashbox.ru/health/ready >/dev/null
printf '%s\n' "$sha" > "$app/.deployed-revision"
echo "Deployed $sha; rollback backup: $backup"
