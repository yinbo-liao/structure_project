"""REL-001 durable background jobs: lifecycle, failure, authz and opt-in paths."""
import time
import uuid

import pytest

from app.models import BackgroundJob, StructureFinalInspection


def _wait_for_job(client, headers, job_id, timeout=15.0):
    deadline = time.time() + timeout
    last = None
    while time.time() < deadline:
        response = client.get(f"/api/v1/jobs/{job_id}", headers=headers)
        assert response.status_code == 200, response.text
        last = response.json()
        if last["status"] in {"succeeded", "failed", "partial"}:
            return last
        time.sleep(0.1)
    raise AssertionError(f"job {job_id} did not finish: {last}")


def test_job_submit_poll_and_list_lifecycle(client, admin_headers, make_project):
    project = make_project()
    submitted = client.post(
        "/api/v1/jobs",
        headers=admin_headers,
        json={"project_id": project["id"], "kind": "ndt_sync_project", "payload": {}},
    )
    assert submitted.status_code == 202, submitted.text
    body = submitted.json()
    assert body["status"] in {"queued", "running", "succeeded"}
    job_id = body["id"]

    finished = _wait_for_job(client, admin_headers, job_id)
    assert finished["status"] == "succeeded", finished
    assert finished["progress"] == 100
    assert finished["error"] is None
    assert finished["result"] is not None
    assert finished["started_at"] and finished["finished_at"]
    assert finished["links"]["self"] == f"/api/v1/jobs/{job_id}"

    listing = client.get(
        "/api/v1/jobs", headers=admin_headers,
        params={"project_id": project["id"], "limit": 10},
    )
    assert listing.status_code == 200, listing.text
    assert listing.headers["X-Total-Count"] == "1"
    assert listing.json()[0]["id"] == job_id

    detail = client.get(f"/api/v1/jobs/{job_id}", headers=admin_headers)
    assert detail.status_code == 200
    assert detail.json()["kind"] == "ndt_sync_project"


def test_failed_job_records_error_summary_without_partial_writes(
    client, admin_headers, make_project, db_session
):
    project = make_project()
    submitted = client.post(
        "/api/v1/jobs",
        headers=admin_headers,
        json={
            "project_id": project["id"],
            "kind": "ai_assistant_chat",
            "payload": {"message": "hello", "conversation_id": 999999},
        },
    )
    assert submitted.status_code == 202, submitted.text
    job_id = submitted.json()["id"]
    finished = _wait_for_job(client, admin_headers, job_id)
    assert finished["status"] == "failed"
    assert "Conversation not found" in finished["error"]
    assert finished["finished_at"]
    db_session.expire_all()
    job = db_session.query(BackgroundJob).filter(BackgroundJob.id == job_id).first()
    assert job.status == "failed"
    assert job.result is None
    # No stray final inspection/conversation data created by the failed job.
    assert db_session.query(StructureFinalInspection).filter_by(
        project_id=project["id"]
    ).count() == 0


def test_job_authorization_scopes_to_project_and_owner(
    client, admin_headers, make_user, make_project, monkeypatch
):
    monkeypatch.setenv("LOGIN_RATE_LIMIT", "100")
    project_a = make_project("Jobs A")
    project_b = make_project("Jobs B")
    owner, owner_headers = make_user(role="inspector")
    other, other_headers = make_user(role="inspector")
    for user in (owner, other):
        # Assign owner to A and other to B.
        target = project_a if user is owner else project_b
        assigned = client.post(
            f"/api/v1/users/{user['id']}/assign-projects",
            headers=admin_headers,
            json={"project_ids": [target["id"]]},
        )
        assert assigned.status_code == 200, assigned.text

    unauthorised = client.post(
        "/api/v1/jobs",
        headers=other_headers,
        json={"project_id": project_a["id"], "kind": "ndt_sync_project", "payload": {}},
    )
    assert unauthorised.status_code == 403

    created = client.post(
        "/api/v1/jobs",
        headers=owner_headers,
        json={"project_id": project_a["id"], "kind": "ndt_sync_project", "payload": {}},
    )
    assert created.status_code == 202, created.text
    job_id = created.json()["id"]
    _wait_for_job(client, owner_headers, job_id)

    assert client.get(f"/api/v1/jobs/{job_id}", headers=owner_headers).status_code == 200
    assert client.get(f"/api/v1/jobs/{job_id}", headers=admin_headers).status_code == 200
    assert client.get(f"/api/v1/jobs/{job_id}", headers=other_headers).status_code == 403
    # Non-admin list only includes own jobs.
    other_list = client.get("/api/v1/jobs", headers=other_headers)
    assert other_list.status_code == 200
    assert all(item["user_id"] == other["id"] for item in other_list.json())


def test_invalid_job_kind_is_rejected(client, admin_headers, make_project):
    project = make_project()
    response = client.post(
        "/api/v1/jobs",
        headers=admin_headers,
        json={"project_id": project["id"], "kind": "drop_database", "payload": {}},
    )
    assert response.status_code == 422
    assert "Unsupported job kind" in response.json()["detail"]


def test_async_jobs_opt_in_wraps_assistant_chat(
    client, admin_headers, make_project, monkeypatch
):
    monkeypatch.setenv("ASYNC_JOBS", "true")
    project = make_project()
    response = client.post(
        "/api/v1/ai/assistant/chat",
        headers=admin_headers,
        json={"project_id": project["id"], "message": "How many joints are there?"},
    )
    assert response.status_code == 202, response.text
    body = response.json()
    assert body["kind"] == "ai_assistant_chat"
    finished = _wait_for_job(client, admin_headers, body["id"])
    assert finished["status"] == "succeeded", finished
    assert finished["result"]["conversation_id"]


def test_async_jobs_opt_in_wraps_ndt_sync(client, admin_headers, make_project, monkeypatch):
    monkeypatch.setenv("ASYNC_JOBS", "true")
    project = make_project()
    response = client.post(
        f"/api/v1/ndt-sync/sync/project/{project['id']}",
        headers=admin_headers,
    )
    assert response.status_code == 202, response.text
    finished = _wait_for_job(client, admin_headers, response.json()["id"])
    assert finished["status"] == "succeeded", finished
    assert finished["kind"] == "ndt_sync_project"
