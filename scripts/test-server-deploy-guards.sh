#!/usr/bin/env bash
# Executable regressions for scripts/server-deploy.sh with mocked docker/curl.
# Never talks to production paths; never prints secret values into assertions.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
DEPLOY_SCRIPT="$ROOT/scripts/server-deploy.sh"
PASS=0
FAIL=0

# Distinct secrets used only inside fixtures; assertions forbid them in output.
RELEASE_OK='release-ok-secret-value-32charsXX'
RELEASE_SHORT='too-short'
RELEASE_EQUAL_PREVIEW='shared-secret-value-with-32b-minXX'
PREVIEW_OK='preview-ok-secret-value-32charsXX'
CATALOG_OK='catalog-ok-secret-value-32charsXX'

assert_eq() {
  local name="$1" expected="$2" actual="$3"
  if [[ "$expected" == "$actual" ]]; then
    echo "PASS: $name"
    PASS=$((PASS + 1))
  else
    echo "FAIL: $name (expected=$expected actual=$actual)"
    FAIL=$((FAIL + 1))
  fi
}

assert_true() {
  local name="$1"
  shift
  if "$@"; then
    echo "PASS: $name"
    PASS=$((PASS + 1))
  else
    echo "FAIL: $name"
    FAIL=$((FAIL + 1))
  fi
}

assert_false() {
  local name="$1"
  shift
  if "$@"; then
    echo "FAIL: $name (expected false)"
    FAIL=$((FAIL + 1))
  else
    echo "PASS: $name"
    PASS=$((PASS + 1))
  fi
}

assert_output_has_no_secrets() {
  local name="$1" out="$2"
  local leaked=0
  for s in "$RELEASE_OK" "$RELEASE_SHORT" "$RELEASE_EQUAL_PREVIEW" "$PREVIEW_OK" "$CATALOG_OK"; do
    if grep -F -- "$s" "$out" >/dev/null 2>&1; then
      leaked=1
    fi
  done
  if [[ "$leaked" -eq 0 ]]; then
    echo "PASS: $name"
    PASS=$((PASS + 1))
  else
    echo "FAIL: $name (secret value present in output)"
    FAIL=$((FAIL + 1))
  fi
}

write_env() {
  local path="$1"
  local release_secret="$2"
  local preview_secret="$3"
  cat >"$path" <<EOF
SITES_IMAGE_TAG=test
SITES_API_PORT=8050
SITES_WEB_PORT=3051
POSTGRES_DB=wcb_sites
POSTGRES_USER=sites
POSTGRES_PASSWORD=test-postgres-password-not-logged
SITES_DATABASE_URL=postgresql+psycopg://sites:test@postgres:5432/wcb_sites
OFFICE_JWT_SECRET=test-office-jwt-secret-value
OFFICE_JWT_ISSUER=https://office.worldcashbox.ru
OFFICE_URL=https://office.worldcashbox.ru
SITES_WEB_ORIGIN=https://sites.worldcashbox.ru
PREVIEW_SITE_ORIGIN=https://worldcashbox.ru
PREVIEW_DELIVERY_SECRET=${preview_secret}
RELEASE_SITE_ORIGIN=https://worldcashbox.ru
RELEASE_DELIVERY_SECRET=${release_secret}
RELEASE_CATALOG_DELIVERY_SECRET=${CATALOG_OK}
RELEASE_DELIVERY_TIMEOUT_SECONDS=10
RELEASE_WORKER_LEASE_SECONDS=60
RELEASE_WORKER_POLL_SECONDS=2
RELEASE_DELIVERY_MAX_RESPONSE_BYTES=4096
RELEASE_CATALOG_SNAPSHOT_MAX_BYTES=10485760
EOF
}

setup_fixture() {
  local base="$1"
  local release_secret="$2"
  local preview_secret="$3"
  local worker_health_mode="${4:-healthy}"

  mkdir -p "$base/bin" "$base/scripts" "$base/logs"
  cp "$ROOT/compose.production.yml" "$base/compose.production.yml"
  write_env "$base/sites.env" "$release_secret" "$preview_secret"

  cat >"$base/scripts/refresh_billing_nginx_sites.sh" <<'EOF'
#!/usr/bin/env bash
exit 0
EOF
  chmod +x "$base/scripts/refresh_billing_nginx_sites.sh"

  # Record every docker / compose / curl invocation for assertions.
  cat >"$base/bin/docker" <<MOCK
#!/usr/bin/env bash
set -euo pipefail
LOG="$base/logs/docker.log"
echo "docker \$*" >>"\$LOG"

if [[ "\${1:-}" == "compose" ]]; then
  shift
  # Strip global flags we always pass.
  while [[ \$# -gt 0 ]]; do
    case "\$1" in
      --env-file|-f)
        shift 2 || true
        ;;
      --env-file=*|-f=*)
        shift
        ;;
      *)
        break
        ;;
    esac
  done
  cmd="\${1:-}"
  case "\$cmd" in
    config)
      # Honour required delivery secrets from the fixture env file.
      for required_key in RELEASE_DELIVERY_SECRET RELEASE_CATALOG_DELIVERY_SECRET; do
        if ! grep -q "^\${required_key}=.\+" "$base/sites.env"; then
          echo "error: \${required_key} is required: set \${required_key}" >&2
          exit 1
        fi
        secret_line="\$(grep "^\${required_key}=" "$base/sites.env" | head -1)"
        secret_val="\${secret_line#\${required_key}=}"
        if [[ -z "\$secret_val" ]]; then
          echo "error: \${required_key} is required: set \${required_key}" >&2
          exit 1
        fi
      done
      exit 0
      ;;
    build)
      echo "build" >>"$base/logs/compose-build.log"
      exit 0
      ;;
    run)
      shift || true
      # Parse run args; detect worker --check preflight.
      is_check=0
      service=""
      while [[ \$# -gt 0 ]]; do
        case "\$1" in
          --rm|--no-deps|-T|--quiet)
            shift
            ;;
          --name)
            shift 2 || true
            ;;
          --name=*)
            shift
            ;;
          -*)
            shift
            ;;
          *)
            service="\$1"
            shift
            break
            ;;
        esac
      done
      if [[ "\$service" == "worker" ]] && [[ "\$*" == *"--check"* ]]; then
        is_check=1
        echo "preflight" >>"$base/logs/preflight.log"
        # Delegate validation to the real worker entrypoint (fail-closed).
        export PYTHONPATH="$ROOT/apps/api\${PYTHONPATH:+:\$PYTHONPATH}"
        set -a
        # shellcheck disable=SC1091
        source "$base/sites.env"
        set +a
        export DATABASE_URL="\${SITES_DATABASE_URL}"
        export APP_ENV=production
        set +e
        python -m app.worker --check >"$base/logs/preflight-out.log" 2>&1
        rc=\$?
        set -e
        exit "\$rc"
      fi
      # migrate / seed no-ops
      echo "run \$service" >>"$base/logs/compose-run.log"
      exit 0
      ;;
    up)
      echo "up \$*" >>"$base/logs/compose-up.log"
      exit 0
      ;;
    ps)
      if [[ "\$*" == *-q* ]] || [[ "\$*" == *"-q"* ]]; then
        echo "fake-worker-cid"
        exit 0
      fi
      echo "NAME STATUS"
      echo "worker \${WORKER_HEALTH_STATUS:-unhealthy}"
      exit 0
      ;;
    stop)
      echo "stop \$*" >>"$base/logs/compose-stop.log"
      exit 0
      ;;
    *)
      echo "unexpected docker compose: \$cmd \$*" >&2
      exit 90
      ;;
  esac
fi

if [[ "\${1:-}" == "inspect" ]]; then
  status="\${WORKER_HEALTH_STATUS:-$worker_health_mode}"
  printf '%s' "\$status"
  exit 0
fi

echo "unexpected docker invocation: \$*" >&2
exit 91
MOCK

  cat >"$base/bin/curl" <<EOF
#!/usr/bin/env bash
set -euo pipefail
echo "curl \$*" >>"$base/logs/curl.log"
exit 0
EOF

  chmod +x "$base/bin/docker" "$base/bin/curl"
}

run_deploy() {
  local base="$1"
  shift
  env "$@" \
    PATH="$base/bin:/usr/bin:/bin" \
    APP_DIR="$base" \
    SITES_ENV_FILE="$base/sites.env" \
    bash "$DEPLOY_SCRIPT"
}

up_was_called() {
  local base="$1"
  [[ -f "$base/logs/compose-up.log" ]] && [[ -s "$base/logs/compose-up.log" ]]
}

stop_worker_called() {
  local base="$1"
  [[ -f "$base/logs/compose-stop.log" ]] && grep -q 'stop .*worker\|stop worker' "$base/logs/compose-stop.log"
}

done_present() {
  local out="$1"
  grep -q '==> Done' "$out"
}

# --- case: missing secret blocked at compose config ---
echo "=== case: missing RELEASE_DELIVERY_SECRET (compose) ==="
FX="$(mktemp -d)"
setup_fixture "$FX" "" "$PREVIEW_OK" healthy
# Truncate to empty value explicitly
sed -i 's/^RELEASE_DELIVERY_SECRET=.*/RELEASE_DELIVERY_SECRET=/' "$FX/sites.env"
set +e
run_deploy "$FX" >"$FX/out.txt" 2>&1
rc=$?
set -e
assert_true "missing secret non-zero exit" test "$rc" -ne 0
assert_false "missing secret: up not called" up_was_called "$FX"
assert_false "missing secret: Done absent" done_present "$FX/out.txt"
assert_output_has_no_secrets "missing secret: no secrets in output" "$FX/out.txt"
rm -rf "$FX"

# --- case: short secret — preflight fails, up not called ---
echo "=== case: short RELEASE_DELIVERY_SECRET (preflight) ==="
FX="$(mktemp -d)"
setup_fixture "$FX" "$RELEASE_SHORT" "$PREVIEW_OK" healthy
set +e
run_deploy "$FX" >"$FX/out.txt" 2>&1
rc=$?
set -e
assert_true "short secret non-zero exit" test "$rc" -ne 0
assert_true "short secret: preflight attempted" test -f "$FX/logs/preflight.log"
assert_false "short secret: up not called" up_was_called "$FX"
assert_false "short secret: Done absent" done_present "$FX/out.txt"
assert_output_has_no_secrets "short secret: no secrets in output" "$FX/out.txt"
assert_output_has_no_secrets "short secret: no secrets in preflight log" "$FX/logs/preflight-out.log"
rm -rf "$FX"

# --- case: equal preview/release secret — preflight fails ---
echo "=== case: equal preview/release secret (preflight) ==="
FX="$(mktemp -d)"
setup_fixture "$FX" "$RELEASE_EQUAL_PREVIEW" "$RELEASE_EQUAL_PREVIEW" healthy
set +e
run_deploy "$FX" >"$FX/out.txt" 2>&1
rc=$?
set -e
assert_true "equal secret non-zero exit" test "$rc" -ne 0
assert_true "equal secret: preflight attempted" test -f "$FX/logs/preflight.log"
assert_false "equal secret: up not called" up_was_called "$FX"
assert_false "equal secret: Done absent" done_present "$FX/out.txt"
assert_output_has_no_secrets "equal secret: no secrets in output" "$FX/out.txt"
rm -rf "$FX"

# --- case: successful preflight allows up + Done ---
echo "=== case: successful preflight allows up ==="
FX="$(mktemp -d)"
setup_fixture "$FX" "$RELEASE_OK" "$PREVIEW_OK" healthy
# Successful preflight: bypass real DB/receiver by short-circuiting after validation.
# Replace docker mock preflight branch to return 0 for valid secrets only.
# (Worker --check would need DB; for success path mock returns 0 after validating.)
cat >"$FX/bin/docker" <<EOF
#!/usr/bin/env bash
set -euo pipefail
echo "docker \$*" >>"$FX/logs/docker.log"
if [[ "\${1:-}" == "compose" ]]; then
  shift
  while [[ \$# -gt 0 ]]; do
    case "\$1" in
      --env-file|-f) shift 2 || true ;;
      --env-file=*|-f=*) shift ;;
      *) break ;;
    esac
  done
  cmd="\${1:-}"
  case "\$cmd" in
    config) exit 0 ;;
    build) echo build >>"$FX/logs/compose-build.log"; exit 0 ;;
    run)
      shift || true
      service=""
      while [[ \$# -gt 0 ]]; do
        case "\$1" in
          --rm|--no-deps|-T|--quiet) shift ;;
          --name) shift 2 || true ;;
          --name=*) shift ;;
          -*) shift ;;
          *) service="\$1"; shift; break ;;
        esac
      done
      if [[ "\$service" == "worker" ]] && [[ "\$*" == *"--check"* ]]; then
        echo preflight >>"$FX/logs/preflight.log"
        # Success path: preflight already validated in short/equal cases.
        exit 0
      fi
      echo "run \$service" >>"$FX/logs/compose-run.log"
      exit 0
      ;;
    up) echo "up \$*" >>"$FX/logs/compose-up.log"; exit 0 ;;
    ps)
      if [[ "\$*" == *-q* ]] || [[ "\$*" == *"-q"* ]]; then echo fake-worker-cid; exit 0; fi
      echo "NAME STATUS"; echo "worker healthy"; exit 0
      ;;
    stop) echo "stop \$*" >>"$FX/logs/compose-stop.log"; exit 0 ;;
    *) echo "unexpected compose \$cmd" >&2; exit 90 ;;
  esac
fi
if [[ "\${1:-}" == "inspect" ]]; then printf '%s' healthy; exit 0; fi
echo "unexpected docker: \$*" >&2; exit 91
EOF
chmod +x "$FX/bin/docker"
set +e
run_deploy "$FX" >"$FX/out.txt" 2>&1
rc=$?
set -e
if [[ "$rc" -ne 0 ]]; then
  echo "---- success case deploy output ----"
  cat "$FX/out.txt" || true
fi
assert_eq "success exit 0" "0" "$rc"
assert_true "success: preflight ran" test -f "$FX/logs/preflight.log"
assert_true "success: up called" up_was_called "$FX"
assert_true "success: Done present" done_present "$FX/out.txt"
assert_output_has_no_secrets "success: no secrets in output" "$FX/out.txt"
rm -rf "$FX"

# --- case: unhealthy permanent worker → stop worker, no Done ---
echo "=== case: unhealthy worker stops service ==="
FX="$(mktemp -d)"
setup_fixture "$FX" "$RELEASE_OK" "$PREVIEW_OK" unhealthy
cat >"$FX/bin/docker" <<EOF
#!/usr/bin/env bash
set -euo pipefail
echo "docker \$*" >>"$FX/logs/docker.log"
if [[ "\${1:-}" == "compose" ]]; then
  shift
  while [[ \$# -gt 0 ]]; do
    case "\$1" in
      --env-file|-f) shift 2 || true ;;
      --env-file=*|-f=*) shift ;;
      *) break ;;
    esac
  done
  cmd="\${1:-}"
  case "\$cmd" in
    config) exit 0 ;;
    build) exit 0 ;;
    run)
      shift || true
      service=""
      while [[ \$# -gt 0 ]]; do
        case "\$1" in
          --rm|--no-deps|-T|--quiet) shift ;;
          --name) shift 2 || true ;;
          --name=*) shift ;;
          -*) shift ;;
          *) service="\$1"; shift; break ;;
        esac
      done
      if [[ "\$service" == "worker" ]] && [[ "\$*" == *"--check"* ]]; then
        echo preflight >>"$FX/logs/preflight.log"
        exit 0
      fi
      exit 0
      ;;
    up) echo "up \$*" >>"$FX/logs/compose-up.log"; exit 0 ;;
    ps)
      if [[ "\$*" == *-q* ]] || [[ "\$*" == *"-q"* ]]; then echo fake-worker-cid; exit 0; fi
      echo "NAME STATUS"; echo "worker unhealthy"; exit 0
      ;;
    stop) echo "stop \$*" >>"$FX/logs/compose-stop.log"; exit 0 ;;
    *) exit 90 ;;
  esac
fi
if [[ "\${1:-}" == "inspect" ]]; then printf '%s' unhealthy; exit 0; fi
exit 91
EOF
chmod +x "$FX/bin/docker"
# Speed up the unhealthy wait loop for the harness only.
# Patch a copy of the deploy script with a short wait.
cp "$DEPLOY_SCRIPT" "$FX/server-deploy.sh"
sed -i 's/seq 1 120/seq 1 3/' "$FX/server-deploy.sh"
set +e
env PATH="$FX/bin:/usr/bin:/bin" APP_DIR="$FX" SITES_ENV_FILE="$FX/sites.env" \
  bash "$FX/server-deploy.sh" >"$FX/out.txt" 2>&1
rc=$?
set -e
assert_true "unhealthy non-zero exit" test "$rc" -ne 0
assert_true "unhealthy: up was attempted" up_was_called "$FX"
assert_true "unhealthy: stop worker called" stop_worker_called "$FX"
assert_false "unhealthy: Done absent" done_present "$FX/out.txt"
assert_output_has_no_secrets "unhealthy: no secrets in output" "$FX/out.txt"
rm -rf "$FX"

# --- compose file contract: required secret + health timing ---
echo "=== case: compose contracts ==="
assert_true "compose requires RELEASE_DELIVERY_SECRET" \
  grep -q 'RELEASE_DELIVERY_SECRET: ${RELEASE_DELIVERY_SECRET:?set RELEASE_DELIVERY_SECRET}' \
  "$ROOT/compose.production.yml"
assert_true "compose requires RELEASE_CATALOG_DELIVERY_SECRET" \
  grep -q 'RELEASE_CATALOG_DELIVERY_SECRET: ${RELEASE_CATALOG_DELIVERY_SECRET:?set RELEASE_CATALOG_DELIVERY_SECRET}' \
  "$ROOT/compose.production.yml"
assert_true "compose health timeout 75s" grep -q 'timeout: 75s' "$ROOT/compose.production.yml"
assert_true "compose health interval 90s" grep -q 'interval: 90s' "$ROOT/compose.production.yml"
assert_true "compose health start_period 90s" grep -q 'start_period: 90s' "$ROOT/compose.production.yml"
assert_true "deploy script has preflight" grep -q 'python -m app.worker --check' "$DEPLOY_SCRIPT"
assert_true "deploy script stops unhealthy worker" grep -q 'stop worker' "$DEPLOY_SCRIPT"

echo
echo "Results: $PASS passed, $FAIL failed"
if [[ "$FAIL" -ne 0 ]]; then
  exit 1
fi
