"""OPS-002 observability: structured request logs, metrics and error-tracking hook."""
import json
import logging
import sys
import types

from app import main as app_main


def test_request_log_is_json_without_tokens_or_body(client, admin_headers, caplog):
    caplog.set_level(logging.INFO, logger="app.main")
    response = client.get(
        "/api/v1/projects",
        headers={**admin_headers, "X-Request-ID": "obs-request-1"},
    )
    assert response.status_code == 200, response.text
    assert response.headers["X-Request-ID"] == "obs-request-1"

    request_records = []
    for record in caplog.records:
        message = record.getMessage()
        if not message.startswith("{"):
            continue
        try:
            payload = json.loads(message)
        except ValueError:
            continue
        if payload.get("event") == "request" and payload.get("path") == "/api/v1/projects":
            request_records.append((record, payload))
    assert request_records, "expected a structured request log entry"
    record, payload = request_records[-1]
    assert payload["request_id"] == "obs-request-1"
    assert payload["method"] == "GET"
    assert payload["status"] == 200
    assert "duration_ms" in payload and "route" in payload
    assert payload["route"] == "/api/v1/projects"
    assert payload["user_id"]
    raw = record.getMessage()
    assert admin_headers["Authorization"] not in raw
    assert "Bearer " not in raw
    assert "password" not in raw.lower()


def test_metrics_include_http_counters_and_latency_histogram(client, admin_headers):
    assert client.get("/health/live").status_code == 200
    response = client.get("/metrics", headers=admin_headers)
    assert response.status_code == 200, response.text
    body = response.text
    assert "# TYPE mpdms_database_up gauge" in body
    assert "# TYPE mpdms_http_requests_total counter" in body
    assert "# TYPE mpdms_http_request_duration_seconds histogram" in body
    assert 'mpdms_http_requests_total{method="GET",route="/health/live",status="200"}' in body
    assert 'mpdms_http_request_duration_seconds_count{method="GET",route="/health/live"}' in body
    # Existing DB/pool gauges are still present.
    assert "mpdms_users_total" in body


def test_error_tracking_is_optional_noop_and_initializes_with_fake_sdk(monkeypatch):
    monkeypatch.delenv("SENTRY_DSN", raising=False)
    monkeypatch.setattr(app_main, "_ERROR_TRACKING_INITIALIZED", False)
    assert app_main.init_error_tracking() is None

    calls = {}
    fake_sdk = types.ModuleType("sentry_sdk")
    fake_sdk.initialized = False

    def fake_init(**kwargs):
        calls["init"] = kwargs
        fake_sdk.initialized = True

    fake_sdk.init = fake_init
    fake_sdk.capture_exception = lambda exc: calls.setdefault("captured", []).append(exc)
    monkeypatch.setitem(sys.modules, "sentry_sdk", fake_sdk)
    monkeypatch.setenv("SENTRY_DSN", "https://example.invalid/1")
    monkeypatch.setattr(app_main, "_ERROR_TRACKING_INITIALIZED", False)
    assert app_main.init_error_tracking() is fake_sdk
    assert calls["init"]["dsn"] == "https://example.invalid/1"
    assert calls["init"]["send_default_pii"] is False


def test_unhandled_error_response_hides_exception_and_logs_request_id(caplog):
    import asyncio

    from starlette.requests import Request

    caplog.set_level(logging.INFO, logger="app.main")
    scope = {
        "type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1",
        "method": "GET", "scheme": "http", "path": "/api/v1/boom",
        "raw_path": b"/api/v1/boom", "query_string": b"", "root_path": "",
        "headers": [], "client": ("127.0.0.1", 12345),
        "server": ("testserver", 80),
        "state": {"request_id": "err-123"},
    }
    request = Request(scope)
    response = asyncio.run(
        app_main.general_exception_handler(
            request, RuntimeError("boom with secret-token-should-not-leak")
        )
    )
    assert response.status_code == 500
    body = response.body.decode()
    assert "secret-token-should-not-leak" not in body
    assert '"request_id":"err-123"' in body
    error_logs = [
        json.loads(record.getMessage())
        for record in caplog.records
        if record.getMessage().startswith("{")
    ]
    assert any(
        entry.get("event") == "unhandled_error"
        and entry.get("request_id") == "err-123"
        and entry.get("error_type") == "RuntimeError"
        for entry in error_logs
    )
