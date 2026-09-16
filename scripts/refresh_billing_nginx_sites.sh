#!/usr/bin/env bash
set -euo pipefail

BILLING_DIR="${BILLING_DIR:-/root/-Mobile-application-for-expense-tracking/backend}"
APP_DIR="${APP_DIR:-/opt/wcb-sites}"
NGINX_CONF="$BILLING_DIR/nginx.conf"
COMPOSE_NETWORK="${SITES_EDGE_NETWORK:-wcb-sites_edge}"
CERT_DIR="/etc/letsencrypt/live/sites.worldcashbox.ru"

if [[ -f "$CERT_DIR/fullchain.pem" && -f "$CERT_DIR/privkey.pem" ]]; then
  SNIPPET="$APP_DIR/deploy/nginx/billing-sites.conf"
else
  SNIPPET="$APP_DIR/deploy/nginx/billing-sites.init.conf"
fi

python3 - "$NGINX_CONF" "$SNIPPET" <<'PY'
import re
import sys
from pathlib import Path

nginx_path = Path(sys.argv[1])
snippet_path = Path(sys.argv[2])
text = nginx_path.read_text(encoding="utf-8")
snippet = snippet_path.read_text(encoding="utf-8").strip() + "\n\n"
markers = ("# WCB Sites (sites.worldcashbox.ru)", "# WCB Sites ACME bootstrap (sites.worldcashbox.ru)")

if any(marker in text for marker in markers):
    patterns = [
        r"[ \t]*# WCB Sites ACME bootstrap \(sites\.worldcashbox\.ru\).*?(?=\n    # [A-Za-z]|\n    server \{\n        listen 80;\n        server_name _|\Z)",
        r"[ \t]*# WCB Sites \(sites\.worldcashbox\.ru\).*?(?=\n    # [A-Za-z]|\n    server \{\n        listen 80;\n        server_name _|\Z)",
    ]
    for pattern in patterns:
        if re.search(pattern, text, flags=re.S):
            text, count = re.subn(pattern, snippet, text, count=1, flags=re.S)
            if count:
                break
    else:
        raise SystemExit("WCB Sites marker found but replacement failed")
else:
    insert_at = text.find("# WCB Site Chat")
    if insert_at < 0:
        insert_at = text.find("# Kanban")
    if insert_at < 0:
        insert_at = text.find("# Office")
    if insert_at < 0:
        raise SystemExit("Could not find insertion point for WCB Sites")
    text = text[:insert_at] + snippet + text[insert_at:]

nginx_path.write_text(text, encoding="utf-8")
PY

docker network connect "$COMPOSE_NETWORK" billing-nginx 2>/dev/null || true
docker exec billing-nginx nginx -t
docker exec billing-nginx nginx -s reload
echo "billing-nginx reloaded for sites.worldcashbox.ru using $(basename "$SNIPPET")"
