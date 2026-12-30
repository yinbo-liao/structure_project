"""SEC-007: AI quotas, prompt redaction, scoping and request audit."""
import json

import pytest
from fastapi import HTTPException

from app.models import (
    AuditLog,
    StructureFinalInspection,
    StructureMasterJointList,
    User as UserModel,
    WelderRegister,
    WPSRegister,
)
from app.services import assistant_graph
from app.services.assistant_service import AssistantService
from app.services.data_quality_service import clear_scan_cache
from app.services.llm_client import LLMError, LLMResult, ToolCall
from app.services.rag_service import clear_rag_cache


@pytest.fixture(autouse=True)
def _clear_ai_caches():
    clear_scan_cache()
    clear_rag_cache()
    yield
    clear_scan_cache()
    clear_rag_cache()


def _admin(db):
    return db.query(UserModel).filter(UserModel.email == "admin@mpdms.com").first()


def _seed_project_data(db, project_id, *, suffix, joint_no, mismatch=False):
    db.add_all([
        WPSRegister(project_id=project_id, wps_no=f"WPS-{suffix}"),
        WelderRegister(project_id=project_id, welder_no=f"W-{suffix}"),
    ])
    final = StructureFinalInspection(
        project_id=project_id,
        joint_no=joint_no,
        draw_no=f"D-{suffix}",
        structure_category="COL",
        page_no="1",
        block_no="B-1",
        wps_no=f"WPS-{'1O0' if mismatch else suffix}",
        welder_no=f"W-{'999' if mismatch else suffix}",
    )
    db.add(final)
    joint = StructureMasterJointList(
        project_id=project_id,
        joint_no=joint_no,
        draw_no=f"D-{suffix}",
        structure_category="COL",
        page_no="1",
        drawing_rev="A",
    )
    db.add(joint)
    db.commit()
    db.refresh(final)
    return final


def test_user_daily_quota_returns_429_with_retry_after(client, admin_headers, monkeypatch):
    monkeypatch.setenv("AI_USER_DAILY_QUOTA", "1")
    payload = {"message": "hello", "messages": []}
    first = client.post("/api/v1/ai/chat", headers=admin_headers, json=payload)
    assert first.status_code == 200, first.text
    second = client.post("/api/v1/ai/chat", headers=admin_headers, json=payload)
    assert second.status_code == 429, second.text
    assert "quota" in second.json()["detail"].lower()
    assert second.headers["Retry-After"]


def test_project_daily_quota_is_per_project(client, admin_headers, make_project, monkeypatch):
    monkeypatch.setenv("AI_PROJECT_DAILY_QUOTA", "1")
    project_a = make_project()
    project_b = make_project()
    payload_a = {"message": "hello", "project_id": project_a["id"], "messages": []}
    payload_b = {"message": "hello", "project_id": project_b["id"], "messages": []}

    assert client.post("/api/v1/ai/chat", headers=admin_headers, json=payload_a).status_code == 200
    blocked = client.post("/api/v1/ai/chat", headers=admin_headers, json=payload_a)
    assert blocked.status_code == 429, blocked.text
    assert "quota" in blocked.json()["detail"].lower()
    # A different project has its own project quota.
    assert client.post("/api/v1/ai/chat", headers=admin_headers, json=payload_b).status_code == 200


def test_assistant_chat_also_enforces_quota(client, admin_headers, make_project, monkeypatch):
    monkeypatch.setenv("AI_USER_DAILY_QUOTA", "1")
    project = make_project()
    payload = {"project_id": project["id"], "message": "How many joints?"}
    first = client.post("/api/v1/ai/assistant/chat", headers=admin_headers, json=payload)
    assert first.status_code == 200, first.text
    second = client.post("/api/v1/ai/assistant/chat", headers=admin_headers, json=payload)
    assert second.status_code == 429, second.text
    assert second.headers["Retry-After"]


def test_legacy_prompt_excludes_secret_context_and_environment(
    client, admin_headers, monkeypatch
):
    captured = {}

    class FakeClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def post(self, url, headers=None, json=None):
            captured["messages"] = json["messages"]

            class Response:
                status_code = 200

                @staticmethod
                def json():
                    return {"choices": [{"message": {"content": "ok"}}]}

            return Response()

    monkeypatch.setattr("app.routes.ai.DEEPSEEK_API_KEY", "test-key")
    monkeypatch.setattr("app.routes.ai.httpx.AsyncClient", FakeClient)
    monkeypatch.setenv("SECRET_KEY", "env-secret-value-should-not-leak")
    response = client.post(
        "/api/v1/ai/chat",
        headers=admin_headers,
        json={
            "message": "hello",
            "context_data": {
                "password": "context-password-value",
                "api_key": "context-api-key-value",
                "env": {"SECRET_KEY": "nested-env-secret"},
                "note": "visible-context",
                "nested": {"safe": "nested-safe", "access_token": "token-value"},
            },
        },
    )
    assert response.status_code == 200, response.text
    prompt = json.dumps(captured["messages"])
    assert "visible-context" in prompt
    assert "nested-safe" in prompt
    assert "context-password-value" not in prompt
    assert "context-api-key-value" not in prompt
    assert "nested-env-secret" not in prompt
    assert "token-value" not in prompt
    assert "env-secret-value-should-not-leak" not in prompt


def test_ai_chat_writes_metadata_only_audit_record(
    client, admin_headers, make_project, db_session
):
    project = make_project()
    message = "AUDIT_SECRET_PROMPT_XYZ"
    response = client.post(
        "/api/v1/ai/chat",
        headers=admin_headers,
        json={"message": message, "project_id": project["id"], "messages": []},
    )
    assert response.status_code == 200, response.text
    row = (
        db_session.query(AuditLog)
        .filter(AuditLog.entity == "ai_request")
        .order_by(AuditLog.id.desc())
        .first()
    )
    assert row is not None
    assert row.project_id == project["id"]
    details = row.details
    assert details["user_id"]
    assert details["project_id"] == project["id"]
    assert details["endpoint"] == "/api/v1/ai/chat"
    assert "model" in details
    assert "tokens" in details
    assert "duration_ms" in details
    assert details["fallback"] is True
    assert details["status"] == "ok"
    assert message not in json.dumps(details)


def test_assistant_writes_metadata_only_audit_record(client, admin_headers, make_project, db_session):
    project = make_project()
    message = "ASSISTANT_AUDIT_PROMPT_XYZ"
    response = client.post(
        "/api/v1/ai/assistant/chat",
        headers=admin_headers,
        json={"project_id": project["id"], "message": message},
    )
    assert response.status_code == 200, response.text
    row = (
        db_session.query(AuditLog)
        .filter(AuditLog.entity == "ai_request")
        .order_by(AuditLog.id.desc())
        .first()
    )
    assert row is not None
    assert row.details["endpoint"] == "/api/v1/ai/assistant/chat"
    assert row.details["fallback"] is True
    assert row.details["status"] == "ok"
    assert "duration_ms" in row.details and "model" in row.details
    assert message not in json.dumps(row.details)


def test_every_tool_is_project_scoped(make_project, db_session):
    project_a = make_project()
    project_b = make_project()
    final_a = _seed_project_data(
        db_session, project_a["id"], suffix="100", joint_no="J-101", mismatch=True
    )
    final_b = _seed_project_data(
        db_session, project_b["id"], suffix="200", joint_no="J-OTHER-999"
    )

    search = assistant_graph._execute_tool(
        "search_records", {"query": "J-101", "limit": 8}, db_session, project_a["id"]
    )
    record_ids = {item["record_id"] for item in search.get("records", [])}
    assert final_a.id in record_ids
    assert final_b.id not in record_ids

    cross = assistant_graph._execute_tool(
        "search_records", {"query": "J-OTHER-999", "limit": 8}, db_session, project_a["id"]
    )
    assert all(item["record_id"] != final_b.id for item in cross.get("records", []))

    scan = assistant_graph._execute_tool(
        "scan_data_quality", {"limit": 20}, db_session, project_a["id"]
    )
    finding_ids = {item["record_id"] for item in scan.get("findings", [])}
    assert final_a.id in finding_ids
    assert final_b.id not in finding_ids

    summary = assistant_graph._execute_tool(
        "get_project_summary", {}, db_session, project_a["id"]
    )
    assert summary["total_joints"] == 1


def test_tool_output_and_record_snippets_are_capped(monkeypatch):
    monkeypatch.setattr(assistant_graph, "AI_MAX_RECORD_SNIPPET_CHARS", 50)
    payload = assistant_graph._doc_payload(
        {
            "citation_id": "final:1",
            "entity": "final_inspection",
            "record_id": 1,
            "label": "Final",
            "text": "x" * 500,
        }
    )
    assert len(payload["text"]) <= 50 + len("...[truncated]")
    assert payload["text"].endswith("...[truncated]")


def test_token_budget_stops_tool_loop_and_records_error(make_project, db_session, monkeypatch):
    project = make_project()
    _seed_project_data(
        db_session, project["id"], suffix="300", joint_no="J-101"
    )
    monkeypatch.setattr(assistant_graph, "AI_MAX_TOKENS_PER_REQUEST", 5)

    class FakeLLM:
        available = True

        def __init__(self):
            self.calls = 0

        def chat(self, messages, **kwargs):
            self.calls += 1
            return LLMResult(
                content="",
                tool_calls=[ToolCall(id="call-1", name="get_project_summary", arguments={})],
                usage={"total_tokens": 10},
            )

    fake = FakeLLM()
    service = AssistantService(db_session, _admin(db_session), project["id"], llm=fake)
    response = service.chat("What is the project progress?")
    assert fake.calls == 1
    assert response["metrics"]["fallback"] is True
    assert "AI_TOKEN_BUDGET_EXCEEDED" in response["warnings"]
    assert response["tool_runs"] == []

    # Upstream LLM errors map to a clean 502 and leave an error audit row.
    class TimeoutLLM:
        available = True

        def chat(self, messages, **kwargs):
            raise LLMError("timeout", retryable=True)

    service = AssistantService(db_session, _admin(db_session), project["id"], llm=TimeoutLLM())
    with pytest.raises(HTTPException) as exc_info:
        service.chat("Will this time out?")
    assert exc_info.value.status_code == 502
    audit = (
        db_session.query(AuditLog)
        .filter(AuditLog.entity == "ai_request")
        .order_by(AuditLog.id.desc())
        .first()
    )
    assert audit is not None
    assert audit.details["status"] == "error:502"
