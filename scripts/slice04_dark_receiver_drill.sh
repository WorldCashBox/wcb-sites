#!/usr/bin/env bash
# Slice 04 dark receiver drill helper.
# Default is dry-run / read-only. Live HTTP mutations require CONFIRM=1.
#
# Commands:
#   baseline       — write SHA-256 digests for legacy JSON families
#   compare        — compare SITE_ROOT digests to BASELINE_FILE
#   receive-cycle  — ten receive+replay POSTs, changed-replay 409, rollback POST
#   homepage-hash  — SHA-256 of fetched homepage HTML (optional SEO check aid)
#
# Never deletes products/promotions/articles. Never writes under SITE_ROOT.
set -euo pipefail

CONFIRM="${CONFIRM:-0}"
SITE_ROOT="${SITE_ROOT:-}"
BASELINE_FILE="${BASELINE_FILE:-}"
RECEIVER_ORIGIN="${RECEIVER_ORIGIN:-}"
CMS_RELEASE_DELIVERY_SECRET="${CMS_RELEASE_DELIVERY_SECRET:-}"
OUT_DIR="${OUT_DIR:-/tmp}"
RELEASE_COUNT="${RELEASE_COUNT:-10}"
START_RELEASE_NUMBER="${START_RELEASE_NUMBER:-1}"

cmd="${1:-}"

die() {
  echo "ERROR: $*" >&2
  exit 1
}

require_cmd() {
  command -v "$1" >/dev/null 2>&1 || die "missing command: $1"
}

file_sha256() {
  local path="$1"
  if command -v sha256sum >/dev/null 2>&1; then
    sha256sum -- "$path" | awk '{print $1}'
  else
    shasum -a 256 -- "$path" | awk '{print $1}'
  fi
}

# Aggregate digest: path-relative lines "hex  relative/path", sorted, then hashed.
tree_digest() {
  local root="$1"
  local dir="$2"
  local tmp
  tmp="$(mktemp)"
  (
    cd "$root" || exit 1
    if [[ ! -d "$dir" ]]; then
      echo "MISSING_DIR ${dir}"
      exit 0
    fi
    # shellcheck disable=SC2044
    find "$dir" -type f -print0 | sort -z | while IFS= read -r -d '' f; do
      printf '%s  %s\n' "$(file_sha256 "$f")" "$f"
    done
  ) >"$tmp"
  file_sha256 "$tmp"
  rm -f "$tmp"
}

write_baseline() {
  [[ -n "$SITE_ROOT" ]] || die "SITE_ROOT is required"
  [[ -d "$SITE_ROOT" ]] || die "SITE_ROOT is not a directory: $SITE_ROOT"
  require_cmd find
  local stamp out
  stamp="$(date -u +%Y%m%dT%H%M%SZ)"
  out="${OUT_DIR}/slice04-drill-baseline-${stamp}.sha256"
  {
    echo "# slice04 dark receiver baseline"
    echo "# site_root=${SITE_ROOT}"
    echo "# captured_at=${stamp}"
    printf 'products.json %s\n' "$(file_sha256 "${SITE_ROOT}/data/products.json")"
    printf 'promotions.json %s\n' "$(file_sha256 "${SITE_ROOT}/data/promotions.json")"
    printf 'articles_tree %s\n' "$(tree_digest "$SITE_ROOT" "data/articles")"
  } >"$out"
  echo "BASELINE_FILE=${out}"
  cat "$out"
}

compare_baseline() {
  [[ -n "$SITE_ROOT" ]] || die "SITE_ROOT is required"
  [[ -n "$BASELINE_FILE" ]] || die "BASELINE_FILE is required"
  [[ -f "$BASELINE_FILE" ]] || die "BASELINE_FILE not found: $BASELINE_FILE"
  local stamp out products promotions articles
  stamp="$(date -u +%Y%m%dT%H%M%SZ)"
  out="${OUT_DIR}/slice04-drill-compare-${stamp}.sha256"
  products="$(file_sha256 "${SITE_ROOT}/data/products.json")"
  promotions="$(file_sha256 "${SITE_ROOT}/data/promotions.json")"
  articles="$(tree_digest "$SITE_ROOT" "data/articles")"
  {
    echo "# slice04 dark receiver compare"
    echo "# site_root=${SITE_ROOT}"
    echo "# baseline=${BASELINE_FILE}"
    echo "# captured_at=${stamp}"
    printf 'products.json %s\n' "$products"
    printf 'promotions.json %s\n' "$promotions"
    printf 'articles_tree %s\n' "$articles"
  } >"$out"

  local fail=0
  local key expected actual
  while read -r key expected; do
    [[ "$key" == \#* ]] && continue
    [[ -z "$key" ]] && continue
    actual="$(awk -v k="$key" '$1==k {print $2; exit}' "$out")"
    if [[ "$expected" != "$actual" ]]; then
      echo "MISMATCH ${key}: baseline=${expected} current=${actual}" >&2
      fail=1
    else
      echo "OK ${key}"
    fi
  done < <(awk 'NF==2 && $1 !~ /^#/ {print $1, $2}' "$BASELINE_FILE")

  echo "COMPARE_FILE=${out}"
  [[ "$fail" -eq 0 ]] || die "legacy JSON digests changed — abort Sites worker deploy"
  echo "COMPARE_OK"
}

canonical_python() {
  # Emit canonical JSON bytes for checksum (sorted object keys, UTF-8, no spaces).
  python3 - "$@" <<'PY'
import hashlib, json, sys, uuid
from datetime import datetime, timezone

def canonical(value):
    if isinstance(value, list):
        return "[" + ",".join(canonical(v) for v in value) + "]"
    if isinstance(value, dict):
        parts = []
        for key in sorted(value.keys()):
            parts.append(json.dumps(key, ensure_ascii=False) + ":" + canonical(value[key]))
        return "{" + ",".join(parts) + "}"
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))

def checksum(value):
    digest = hashlib.sha256(canonical(value).encode("utf-8")).hexdigest()
    return "sha256:" + digest

hero = {
    "hero": {
        "eyebrow": "Drill",
        "title_line_1": "Кассовое оборудование",
        "title_line_2": "и POS-системы",
        "lead": "Продажа и настройка",
        "supporting_line": "Полная интеграция",
        "primary_cta_label": "Получить консультацию",
        "secondary_cta_label": "Смотреть каталог",
        "benefits": [
            {"key": "equipment_selection", "text": "Подбор"},
            {"key": "one_stop_solution", "text": "Одно окно"},
            {"key": "turnkey_integration", "text": "Под ключ"},
        ],
    }
}

mode = sys.argv[1]
release_number = int(sys.argv[2])
release_id = sys.argv[3] if len(sys.argv) > 3 else str(uuid.uuid4())
entry = {
    "content_type": "page.home",
    "entry_key": "route:/",
    "schema_version": 1,
    "revision_id": str(uuid.uuid4()),
    "payload_checksum": checksum(hero),
    "payload": hero,
}
base = {
    "release_id": release_id,
    "org_id": "wcb",
    "site_key": "worldcashbox",
    "environment": "production",
    "release_number": release_number,
    "renderer_contract": "worldcashbox@1",
    "entries": [entry],
    "assets": [],
    "created_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
}
if mode == "changed":
    raise SystemExit("changed mode is unused; pretty-print the stored body instead")
base["manifest_checksum"] = checksum(base)
sys.stdout.write(json.dumps(base, ensure_ascii=False, separators=(",", ":")))
PY
}

sign_body() {
  local body_file="$1"
  python3 - "$body_file" "$CMS_RELEASE_DELIVERY_SECRET" <<'PY'
import hashlib, hmac, sys
path, secret = sys.argv[1], sys.argv[2]
data = open(path, "rb").read()
print("sha256=" + hmac.new(secret.encode("utf-8"), data, hashlib.sha256).hexdigest())
PY
}

post_receive() {
  local body_file="$1"
  local label="$2"
  local expect="$3"
  local sig
  sig="$(sign_body "$body_file")"
  if [[ "$CONFIRM" != "1" ]]; then
    echo "DRY_RUN POST ${label} expect=${expect} bytes=$(wc -c <"$body_file")"
    return 0
  fi
  [[ -n "$RECEIVER_ORIGIN" ]] || die "RECEIVER_ORIGIN required when CONFIRM=1"
  [[ -n "$CMS_RELEASE_DELIVERY_SECRET" ]] || die "CMS_RELEASE_DELIVERY_SECRET required when CONFIRM=1"
  [[ ${#CMS_RELEASE_DELIVERY_SECRET} -ge 32 ]] || die "CMS_RELEASE_DELIVERY_SECRET must be >= 32 chars"
  local tmp_code tmp_body
  tmp_code="$(mktemp)"
  tmp_body="$(mktemp)"
  curl -sS -o "$tmp_body" -w '%{http_code}' \
    -X POST "${RECEIVER_ORIGIN%/}/api/cms-release/receive" \
    -H "Content-Type: application/json" \
    -H "X-WCB-Release-Signature: ${sig}" \
    --data-binary @"$body_file" >"$tmp_code"
  local code
  code="$(cat "$tmp_code")"
  echo "POST ${label} status=${code}"
  if [[ "$code" != "$expect" ]]; then
    echo "body=$(head -c 400 "$tmp_body")" >&2
    rm -f "$tmp_code" "$tmp_body"
    die "expected HTTP ${expect} for ${label}, got ${code}"
  fi
  rm -f "$tmp_code" "$tmp_body"
}

get_deployment() {
  if [[ "$CONFIRM" != "1" ]]; then
    echo "DRY_RUN GET /api/cms-release/deployment"
    return 0
  fi
  curl -sS -H 'Cache-Control: no-store' \
    "${RECEIVER_ORIGIN%/}/api/cms-release/deployment"
  echo
}

receive_cycle() {
  require_cmd python3
  require_cmd curl
  require_cmd uuidgen || true
  local work first_id first_body i body_file release_id
  local start end rollback_number num
  start="$START_RELEASE_NUMBER"
  [[ "$start" =~ ^[1-9][0-9]*$ ]] || die "START_RELEASE_NUMBER must be a positive integer"
  [[ "$RELEASE_COUNT" =~ ^[1-9][0-9]*$ ]] || die "RELEASE_COUNT must be a positive integer"
  end=$((start + RELEASE_COUNT - 1))
  rollback_number=$((end + 1))
  work="$(mktemp -d "${OUT_DIR}/slice04-drill-XXXXXX")"
  echo "WORK_DIR=${work}"
  echo "RELEASE_NUMBERS=${start}..${end} rollback=${rollback_number}"
  if [[ "$CONFIRM" != "1" ]]; then
    echo "CONFIRM!=1 — dry-run only (no HTTP). Re-run with CONFIRM=1 to mutate receiver."
  fi

  first_id="$(python3 -c 'import uuid; print(uuid.uuid4())')"
  first_body="${work}/release-${start}.json"
  canonical_python normal "$start" "$first_id" >"$first_body"
  post_receive "$first_body" "release-${start}-first" 201
  post_receive "$first_body" "release-${start}-replay" 200

  if [[ "$RELEASE_COUNT" -gt 1 ]]; then
    for num in $(seq $((start + 1)) "$end"); do
      release_id="$(python3 -c 'import uuid; print(uuid.uuid4())')"
      body_file="${work}/release-${num}.json"
      canonical_python normal "$num" "$release_id" >"$body_file"
      post_receive "$body_file" "release-${num}-first" 201
      post_receive "$body_file" "release-${num}-replay" 200
    done
  fi

  # Changed replay of first release: same validated envelope, different JSON bytes.
  body_file="${work}/release-${start}-changed.json"
  python3 - "$first_body" "$body_file" <<'PY'
import json, sys
src, dst = sys.argv[1], sys.argv[2]
obj = json.loads(open(src, "r", encoding="utf-8").read())
open(dst, "w", encoding="utf-8").write(json.dumps(obj, ensure_ascii=False, indent=2))
PY
  post_receive "$body_file" "release-${start}-changed" 409

  # Rollback-style new release re-applying first snapshot (new id/number)
  release_id="$(python3 -c 'import uuid; print(uuid.uuid4())')"
  body_file="${work}/rollback.json"
  # Reuse first snapshot payload identity via new envelope number/id
  canonical_python normal "$rollback_number" "$release_id" >"$body_file"
  post_receive "$body_file" "rollback-first" 201
  post_receive "$body_file" "rollback-replay" 200

  echo "=== deployment ==="
  get_deployment
  echo "RECEIVE_CYCLE_OK"
}

homepage_hash() {
  local url="${HOMEPAGE_URL:-${RECEIVER_ORIGIN%/}/}"
  [[ -n "$url" ]] || die "HOMEPAGE_URL or RECEIVER_ORIGIN required"
  require_cmd curl
  local tmp
  tmp="$(mktemp)"
  if [[ "$CONFIRM" != "1" ]]; then
    echo "DRY_RUN GET ${url}"
    rm -f "$tmp"
    return 0
  fi
  curl -sS -L "$url" -o "$tmp"
  echo "homepage_sha256 $(file_sha256 "$tmp") url=${url}"
  rm -f "$tmp"
}

case "$cmd" in
  baseline) write_baseline ;;
  compare) compare_baseline ;;
  receive-cycle) receive_cycle ;;
  homepage-hash) homepage_hash ;;
  *)
    cat <<'EOF'
Usage: slice04_dark_receiver_drill.sh <baseline|compare|receive-cycle|homepage-hash>

Env:
  SITE_ROOT                  Absolute site checkout (for baseline/compare)
  BASELINE_FILE              Digest file from baseline (for compare)
  RECEIVER_ORIGIN            e.g. https://worldcashbox.ru (live receive-cycle)
  CMS_RELEASE_DELIVERY_SECRET  HMAC secret (>=32); required when CONFIRM=1
  CONFIRM=1                  Enable live HTTP / homepage fetch (default 0)
  OUT_DIR                    Temp/output directory (default /tmp)
  RELEASE_COUNT              Number of distinct releases (default 10)
  START_RELEASE_NUMBER       First release_number (default 1; use active+1 on prod)
  HOMEPAGE_URL               Override for homepage-hash
EOF
    exit 1
    ;;
esac
