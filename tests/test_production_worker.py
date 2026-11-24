from __future__ import annotations

import re
import signal
import time
from pathlib import Path

import httpx
import pytest
from sqlalchemy import func, select

from app.config import Settings, minimum_release_worker_lease_seconds
from app.integrations.release_delivery import ReleaseDeliveryClient
from app.models import (
    AuditEvent,
    DeliveryAttempt,
    ObservedDeployment,
    OutboxEvent,
    Release,
)
from app import worker as worker_mod
from tests.conftest import TEST_DB_URL

ROOT = Path(__file__).resolve().parents[1]
RELEASE_SECRET = "release-secret-value-with-32b-min!!"
PREVIEW_SECRET = "preview-secret-value-with-32b-min!!"
CATALOG_SECRET = "catalog-secret-value-with-32b-min!!"


def _settings(**overrides) -> Settings:
    base = {
        "app_env": "production",
        "office_jwt_secret": "test-sites-secret",
        "office_jwt_issuer": "https://office.worldcashbox.ru",
        "office_jwt_audience": "sites",
        "office_url": "https://office.worldcashbox.ru",
        "preview_site_origin": "https://worldcashbox.ru",
        "preview_delivery_secret": PREVIEW_SECRET,
        "release_site_origin": "https://worldcashbox.ru",
        "release_delivery_secret": RELEASE_SECRET,
        "release_catalog_delivery_secret": CATALOG_SECRET,
        "release_delivery_timeout_seconds": 10.0,
        "release_worker_lease_seconds": 60,
        "release_worker_poll_seconds": 0.05,
        "cors_origins": "https://sites.worldcashbox.ru",
        "database_url": TEST_DB_URL,
    }
    base.update(overrides)
    return Settings(_env_file=None, **base)


def test_worker_rejects_missing_release_secret():
    with pytest.raises(RuntimeError, match="RELEASE_DELIVERY_SECRET is required"):
        _settings(release_delivery_secret="").validate_worker_configuration()


def test_worker_rejects_short_release_secret():
    with pytest.raises(RuntimeError, match="at least 32 characters"):
        _settings(release_delivery_secret="too-short").validate_worker_configuration()


def test_worker_rejects_equal_preview_secret():
    with pytest.raises(RuntimeError, match="distinct"):
        _settings(
            release_delivery_secret=PREVIEW_SECRET,
            preview_delivery_secret=PREVIEW_SECRET,
        ).validate_worker_configuration()


def test_worker_rejects_missing_catalog_secret():
    with pytest.raises(RuntimeError, match="RELEASE_CATALOG_DELIVERY_SECRET"):
        _settings(release_catalog_delivery_secret="").validate_worker_configuration()


def test_worker_rejects_catalog_equal_release_secret():
    with pytest.raises(RuntimeError, match="distinct"):
        _settings(
            release_catalog_delivery_secret=RELEASE_SECRET,
        ).validate_worker_configuration()


@pytest.mark.parametrize(
    "origin",
    [
        "http://worldcashbox.ru",
        "https://example.com",
        "https://worldcashbox.ru/path",
        "https://user:pass@worldcashbox.ru",
        "not-a-url",
    ],
)
def test_worker_rejects_insecure_release_origin(origin):
    with pytest.raises(RuntimeError, match="RELEASE_SITE_ORIGIN"):
        _settings(release_site_origin=origin).validate_worker_configuration()


def test_worker_rejects_insufficient_lease():
    timeout = 10.0
    min_lease = minimum_release_worker_lease_seconds(timeout)
    with pytest.raises(RuntimeError, match="RELEASE_WORKER_LEASE_SECONDS"):
        _settings(
            release_delivery_timeout_seconds=timeout,
            release_worker_lease_seconds=min_lease - 1,
        ).validate_worker_configuration()


def test_worker_accepts_valid_configuration():
    _settings().validate_worker_configuration()


def test_main_exits_nonzero_on_invalid_worker_config(monkeypatch):
    monkeypatch.setattr(
        worker_mod,
        "get_settings",
        lambda: _settings(release_delivery_secret=""),
    )
    logged: list[str] = []

    def capture_error(msg, *args, **kwargs):  # noqa: ANN001
        logged.append(msg % args if args else str(msg))

    monkeypatch.setattr(worker_mod.logger, "error", capture_error)
    assert worker_mod.main([]) == 1
    assert any("worker startup refused" in line for line in logged)
    assert all(RELEASE_SECRET not in line for line in logged)


def test_validation_errors_never_include_secret_values():
    secret = "unique-secret-must-not-appear-in-err!"
    with pytest.raises(RuntimeError) as exc_info:
        _settings(
            release_delivery_secret=secret,
            preview_delivery_secret=secret,
        ).validate_worker_configuration()
    assert secret not in str(exc_info.value)


def test_run_check_success_with_fake_receiver():
    settings = _settings()

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.method == "GET"
        assert request.url.path.endswith("/api/cms-release/deployment")
        return httpx.Response(
            200,
            json={
                "release_id": None,
                "manifest_checksum": None,
                "observed_at": None,
            },
        )

    client = ReleaseDeliveryClient(settings, transport=httpx.MockTransport(handler))
    assert (
        worker_mod.run_check(
            settings,
            delivery_client=client,
            database_probe=lambda: True,
        )
        == 0
    )


def test_run_check_fails_when_database_unavailable():
    settings = _settings()

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={})

    client = ReleaseDeliveryClient(settings, transport=httpx.MockTransport(handler))
    assert (
        worker_mod.run_check(
            settings,
            delivery_client=client,
            database_probe=lambda: False,
        )
        == 1
    )


def test_run_check_fails_when_receiver_unavailable():
    settings = _settings()

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(503, json={"error": "down"})

    client = ReleaseDeliveryClient(settings, transport=httpx.MockTransport(handler))
    assert (
        worker_mod.run_check(
            settings,
            delivery_client=client,
            database_probe=lambda: True,
        )
        == 1
    )


def test_run_check_fails_when_receiver_payload_invalid():
    settings = _settings()

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=b"not-json")

    client = ReleaseDeliveryClient(settings, transport=httpx.MockTransport(handler))
    assert (
        worker_mod.run_check(
            settings,
            delivery_client=client,
            database_probe=lambda: True,
        )
        == 1
    )


def test_run_check_does_not_mutate_tables(db_session, seeded_db):
    from tests.test_release_worker import _create_queued_release

    release = _create_queued_release(db_session, seeded_db)
    db_session.commit()

    before = {
        "releases": db_session.scalar(select(func.count()).select_from(Release)),
        "outbox": db_session.scalar(select(func.count()).select_from(OutboxEvent)),
        "attempts": db_session.scalar(select(func.count()).select_from(DeliveryAttempt)),
        "observed": db_session.scalar(
            select(func.count()).select_from(ObservedDeployment)
        ),
        "audit": db_session.scalar(select(func.count()).select_from(AuditEvent)),
    }
    event = db_session.scalar(
        select(OutboxEvent).where(OutboxEvent.aggregate_id == release.id)
    )
    assert event is not None
    before_event = (
        event.status,
        event.attempts,
        event.claimed_at,
        event.lease_expires_at,
        event.available_at,
        event.completed_at,
    )

    settings = _settings()
    gets = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        gets["n"] += 1
        assert request.method == "GET"
        return httpx.Response(
            200,
            json={
                "release_id": None,
                "manifest_checksum": None,
                "observed_at": None,
            },
        )

    client = ReleaseDeliveryClient(settings, transport=httpx.MockTransport(handler))
    assert (
        worker_mod.run_check(
            settings,
            delivery_client=client,
            database_probe=lambda: True,
        )
        == 0
    )
    assert gets["n"] == 1

    db_session.expire_all()
    after = {
        "releases": db_session.scalar(select(func.count()).select_from(Release)),
        "outbox": db_session.scalar(select(func.count()).select_from(OutboxEvent)),
        "attempts": db_session.scalar(select(func.count()).select_from(DeliveryAttempt)),
        "observed": db_session.scalar(
            select(func.count()).select_from(ObservedDeployment)
        ),
        "audit": db_session.scalar(select(func.count()).select_from(AuditEvent)),
    }
    assert after == before
    event = db_session.scalar(
        select(OutboxEvent).where(OutboxEvent.aggregate_id == release.id)
    )
    assert event is not None
    assert (
        event.status,
        event.attempts,
        event.claimed_at,
        event.lease_expires_at,
        event.available_at,
        event.completed_at,
    ) == before_event
    release_row = db_session.get(Release, release.id)
    assert release_row is not None
    assert release_row.status == "queued"


def test_run_check_against_real_database(prepared_database):
    settings = _settings()

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "release_id": None,
                "manifest_checksum": None,
                "observed_at": None,
            },
        )

    client = ReleaseDeliveryClient(settings, transport=httpx.MockTransport(handler))
    assert worker_mod.run_check(settings, delivery_client=client) == 0


def test_run_loop_handles_sigterm(monkeypatch):
    settings = _settings()
    iterations = {"n": 0}

    class FakeWorker:
        def __init__(self, *args, **kwargs) -> None:
            pass

        def process_one(self) -> bool:
            iterations["n"] += 1
            if iterations["n"] == 1:
                # raise_signal invokes the Python handler; os.kill(SIGTERM) can
                # terminate the interpreter on Windows without running it.
                signal.raise_signal(signal.SIGTERM)
            return False

    class FakeSession:
        def close(self) -> None:
            return None

    monkeypatch.setattr(worker_mod, "ReleaseWorker", FakeWorker)
    monkeypatch.setattr(worker_mod, "SessionLocal", lambda: FakeSession())
    monkeypatch.setattr(worker_mod, "ReleaseDeliveryClient", lambda settings: object())

    started = time.monotonic()
    assert worker_mod.run_loop(settings) == 0
    assert iterations["n"] >= 1
    assert time.monotonic() - started < 5


def _compose_text() -> str:
    return (ROOT / "compose.production.yml").read_text(encoding="utf-8")


def test_compose_worker_has_no_host_ports():
    text = _compose_text()
    worker_block = re.search(
        r"(?ms)^  worker:\n(.*?)(?=^  [a-z]|\Z)",
        text,
    )
    assert worker_block is not None, "worker service missing from compose"
    body = worker_block.group(1)
    assert "ports:" not in body
    assert "python" in body and "app.worker" in body
    assert "read_only: true" in body
    assert "cap_drop:" in body
    assert "no-new-privileges:true" in body
    assert "init: true" in body
    assert "stop_grace_period:" in body
    assert 'command: ["python", "-m", "app.worker"]' in text
    assert 'test: ["CMD", "python", "-m", "app.worker", "--check"]' in text


def test_compose_worker_joins_edge_and_data():
    text = _compose_text()
    worker_block = re.search(
        r"(?ms)^  worker:\n(.*?)(?=^volumes:|\Z)",
        text,
    )
    assert worker_block is not None
    body = worker_block.group(1)
    networks = re.search(r"(?ms)networks:\n((?:      - .+\n)+)", body)
    assert networks is not None
    joined = networks.group(1)
    assert "- edge" in joined
    assert "- data" in joined


def test_compose_api_environment_includes_release_vars():
    text = _compose_text()
    for key in (
        "RELEASE_SITE_ORIGIN",
        "RELEASE_DELIVERY_SECRET",
        "RELEASE_CATALOG_DELIVERY_SECRET",
        "RELEASE_DELIVERY_TIMEOUT_SECONDS",
        "RELEASE_WORKER_LEASE_SECONDS",
        "RELEASE_WORKER_POLL_SECONDS",
        "RELEASE_DELIVERY_MAX_RESPONSE_BYTES",
        "RELEASE_CATALOG_SNAPSHOT_MAX_BYTES",
    ):
        assert key in text


def test_compose_requires_release_delivery_secret():
    text = _compose_text()
    assert (
        "RELEASE_DELIVERY_SECRET: ${RELEASE_DELIVERY_SECRET:?set RELEASE_DELIVERY_SECRET}"
        in text
    )
    assert (
        "RELEASE_CATALOG_DELIVERY_SECRET: ${RELEASE_CATALOG_DELIVERY_SECRET:?set RELEASE_CATALOG_DELIVERY_SECRET}"
        in text
    )


def test_compose_requires_slice05_media_configuration():
    text = _compose_text()
    for key in (
        "MEDIA_S3_ENDPOINT_URL",
        "MEDIA_S3_BUCKET",
        "MEDIA_S3_ACCESS_KEY_ID",
        "MEDIA_S3_SECRET_ACCESS_KEY",
        "MEDIA_PUBLIC_BASE_URL",
        "RELEASE_SNAPSHOT_MAX_BYTES",
    ):
        assert key in text
    assert "MEDIA_S3_SECRET_ACCESS_KEY: ${MEDIA_S3_SECRET_ACCESS_KEY:?set MEDIA_S3_SECRET_ACCESS_KEY}" in text


def test_compose_healthcheck_covers_max_delivery_timeout():
    """Health timeout must exceed Settings max (60s); interval must exceed timeout."""
    text = _compose_text()
    worker_block = re.search(r"(?ms)^  worker:\n(.*?)(?=^volumes:|\Z)", text)
    assert worker_block is not None
    body = worker_block.group(1)
    assert "timeout: 75s" in body
    assert "interval: 90s" in body
    assert "start_period: 90s" in body
    assert "stop_grace_period: 135s" in body


def test_server_deploy_script_has_preflight_and_stop_guards():
    script = (ROOT / "scripts" / "server-deploy.sh").read_text(encoding="utf-8")
    assert "python -m app.worker --check" in script
    assert "Preflight worker image" in script
    assert "up -d api web worker" in script
    preflight_idx = script.index("Preflight worker image")
    up_idx = script.index("up -d api web worker")
    assert preflight_idx < up_idx
    assert "stop worker" in script
    assert "refusing to start api/web/worker" in script
    assert "stopping worker to avoid restart loop" in script
    done_idx = script.index('echo "==> Done"')
    stop_idx = script.index("stopping worker to avoid restart loop")
    assert stop_idx < done_idx
    assert "docker prune" not in script
    assert "volume rm" not in script
    assert "downgrade" not in script.lower()


def test_timeweb_deploy_installs_the_release_compose_file():
    workflow = (ROOT / ".github" / "workflows" / "deploy.yml").read_text(
        encoding="utf-8"
    )
    script = (ROOT / "scripts" / "deploy-timeweb.sh").read_text(encoding="utf-8")

    assert "compose.production.yml scripts/deploy-timeweb.sh" in workflow
    assert 'test -s "$release/compose.production.yml"' in script
    assert '"${candidate_compose[@]}" config --quiet' in script
    backup_command = 'cp -a "$app/compose.production.yml" "$backup/compose.production.yml"'
    install_command = (
        'install -m 0644 "$release/compose.production.yml" '
        '"$app/compose.production.yml.new"'
    )
    assert backup_command in script
    assert install_command in script
    assert 'mv -f "$app/compose.production.yml.new" "$app/compose.production.yml"' in script
    assert script.index(backup_command) < script.index(install_command)


def test_server_deploy_guards_harness_exists_and_is_executable_contract():
    harness = ROOT / "scripts" / "test-server-deploy-guards.sh"
    assert harness.is_file()
    text = harness.read_text(encoding="utf-8")
    assert "preflight" in text
    assert "stop worker" in text or "compose-stop" in text
    assert "==> Done" in text
    assert "RELEASE_DELIVERY_SECRET" in text


def test_run_check_logs_do_not_include_secrets(monkeypatch):
    settings = _settings()
    logged: list[str] = []

    def capture_info(msg, *args, **kwargs):  # noqa: ANN001
        logged.append(msg % args if args else str(msg))

    monkeypatch.setattr(worker_mod.logger, "info", capture_info)

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "release_id": None,
                "manifest_checksum": None,
                "observed_at": None,
            },
        )

    client = ReleaseDeliveryClient(settings, transport=httpx.MockTransport(handler))
    assert (
        worker_mod.run_check(
            settings,
            delivery_client=client,
            database_probe=lambda: True,
        )
        == 0
    )
    joined = "\n".join(logged)
    assert RELEASE_SECRET not in joined
    assert PREVIEW_SECRET not in joined
    assert any("worker check ok" in line for line in logged)


def test_production_env_example_documents_release_secrets():
    example = (ROOT / "deploy" / "production.env.example").read_text(encoding="utf-8")
    assert "RELEASE_SITE_ORIGIN=https://worldcashbox.ru" in example
    assert "RELEASE_DELIVERY_SECRET=" in example
    assert "RELEASE_CATALOG_DELIVERY_SECRET=" in example
    assert "RELEASE_CATALOG_SNAPSHOT_MAX_BYTES=10485760" in example
    assert "RELEASE_DELIVERY_TIMEOUT_SECONDS=10" in example
    assert "RELEASE_WORKER_LEASE_SECONDS=60" in example
    assert "RELEASE_WORKER_POLL_SECONDS=2" in example
    assert "RELEASE_DELIVERY_MAX_RESPONSE_BYTES=4096" in example
    assert "never equal" in example.lower() or "must differ" in example.lower()
    assert "never committed" in example.lower()
