"""Durable Idempotency-Key replay semantics for the assistant chat endpoint."""
from datetime import datetime, timedelta, timezone

import pytest

from app.models import AIConversation, AIMessage, IdempotencyRecord
from app.services import assistant_service
from app.services.data_quality_service import clear_scan_cache
from app.services.rag_service import clear_rag_cache

CHAT_URL = "/api/v1/ai/assistant/chat"
KEY_HEADER = "Idempotency-Key"


@pytest.fixture(autouse=True)
def _reset_state():
    clear_scan_cache()
    clear_rag_cache()
    assistant_service.reset_rate_limits()
    yield
    clear_scan_cache()
    clear_rag_cache()
    assistant_service.reset_rate_limits()


def _post(client, headers, project_id, *, key=None, message="Check welder and WPS numbers for typos"):
    request_headers = dict(headers)
    if key is not None:
        request_headers[KEY_HEADER] = key
    return client.post(
        CHAT_URL,
        headers=request_headers,
        json={"project_id": project_id, "message": message},
    )


def test_replays_completed_response_without_duplicate_rows(client, admin_headers, make_project, db_session):
    project = make_project()
    key = "idem-replay-key-0001"
    first = _post(client, admin_headers, project["id"], key=key)
    assert first.status_code == 200, first.text
    assert KEY_HEADER not in first.headers  # response evidence only
    first_body = first.json()
    assert first_body["conversation_id"] > 0

    db_session.expire_all()
    conversations_before = db_session.query(AIConversation).count()
    messages_before = db_session.query(AIMessage).count()

    second = _post(client, admin_headers, project["id"], key=key)
    assert second.status_code == 200, second.text
    assert second.headers.get("Idempotent-Replayed") == "true"
    assert second.json() == first_body

    db_session.expire_all()
    assert db_session.query(AIConversation).count() == conversations_before
    assert db_session.query(AIMessage).count() == messages_before

    records = db_session.query(IdempotencyRecord).filter_by(
        idempotency_key=key, path=CHAT_URL
    ).all()
    assert len(records) == 1
    assert records[0].status_code == 200
    assert records[0].request_hash


def test_same_key_with_different_payload_is_conflict(client, admin_headers, make_project):
    project = make_project()
    key = "idem-conflict-key-0001"
    first = _post(client, admin_headers, project["id"], key=key, message="Check typos")
    assert first.status_code == 200, first.text

    conflict = _post(
        client, admin_headers, project["id"], key=key, message="Show WPS-100"
    )
    assert conflict.status_code == 409
    assert "different request payload" in conflict.json()["detail"]


@pytest.mark.parametrize("key", ["short", "bad key with spaces", "x" * 129, "semi;colon"])
def test_invalid_idempotency_key_is_rejected(client, admin_headers, make_project, key):
    project = make_project()
    response = _post(client, admin_headers, project["id"], key=key)
    assert response.status_code == 422
    assert "Idempotency-Key" in response.json()["detail"]


def test_idempotency_is_scoped_per_user(client, admin_headers, make_user, make_project):
    project = make_project()
    _, other_headers = make_user(role="admin")
    key = "idem-shared-key-0001"
    first = _post(client, admin_headers, project["id"], key=key)
    assert first.status_code == 200, first.text

    other = _post(client, other_headers, project["id"], key=key)
    assert other.status_code == 200, other.text
    assert "Idempotent-Replayed" not in other.headers
    assert other.json()["conversation_id"] != first.json()["conversation_id"]


def test_expired_record_executes_again(client, admin_headers, make_project, db_session):
    project = make_project()
    key = "idem-expiry-key-0001"
    first = _post(client, admin_headers, project["id"], key=key)
    assert first.status_code == 200, first.text

    record = db_session.query(IdempotencyRecord).filter_by(
        idempotency_key=key, path=CHAT_URL
    ).one()
    record.expires_at = datetime.now(timezone.utc) - timedelta(minutes=1)
    db_session.add(record)
    db_session.commit()
    db_session.expire_all()

    second = _post(client, admin_headers, project["id"], key=key)
    assert second.status_code == 200, second.text
    assert "Idempotent-Replayed" not in second.headers
    assert second.json()["conversation_id"] != first.json()["conversation_id"]
    db_session.expire_all()
    assert db_session.query(IdempotencyRecord).filter_by(
        idempotency_key=key, path=CHAT_URL
    ).count() == 1


def test_failed_handler_releases_reservation_for_retry(
    client, admin_headers, make_project, monkeypatch
):
    project = make_project()
    key = "idem-failure-key-0001"
    original = assistant_service.AssistantService.chat

    def failing_chat(self, message, conversation_id=None):
        raise RuntimeError("simulated upstream failure")

    monkeypatch.setattr(assistant_service.AssistantService, "chat", failing_chat)
    failed = _post(client, admin_headers, project["id"], key=key)
    assert failed.status_code == 500

    monkeypatch.setattr(assistant_service.AssistantService, "chat", original)
    retried = _post(client, admin_headers, project["id"], key=key)
    assert retried.status_code == 200, retried.text
    assert "Idempotent-Replayed" not in retried.headers
