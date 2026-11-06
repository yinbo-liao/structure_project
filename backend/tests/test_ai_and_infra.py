"""AI endpoint and infrastructure regression tests."""


def test_ai_project_summary_does_not_error(client, admin_headers, make_project):
    project = make_project()
    response = client.get(
        f"/api/v1/ai/project-summary/{project['id']}", headers=admin_headers
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert isinstance(body.get("summary"), str)
    assert isinstance(body.get("insights"), list)
    assert isinstance(body.get("recommendations"), list)


def test_ai_final_inspection_summary_returns_404_not_500(client, admin_headers):
    response = client.get(
        "/api/v1/ai/inspection-summary/999999",
        headers=admin_headers,
        params={"inspection_type": "final"},
    )
    assert response.status_code == 404, response.text
    assert response.json()["detail"] == "Final inspection not found"


def test_ai_inspection_summary_rejects_unknown_type(client, admin_headers):
    response = client.get(
        "/api/v1/ai/inspection-summary/1",
        headers=admin_headers,
        params={"inspection_type": "pipe"},
    )
    assert response.status_code == 400


def test_ai_strategy_capabilities(client, admin_headers):
    response = client.get("/api/v1/ai/strategy/capabilities", headers=admin_headers)
    assert response.status_code == 200, response.text


def test_ai_chat_requires_authentication(client):
    response = client.post("/api/v1/ai/chat", json={"message": "hello"})
    assert response.status_code == 401


def test_ai_chat_rejects_empty_message(client, admin_headers):
    response = client.post("/api/v1/ai/chat", headers=admin_headers, json={"message": ""})
    assert response.status_code == 400


def test_ai_chat_returns_mock_answer_without_api_key(client, admin_headers):
    response = client.post(
        "/api/v1/ai/chat",
        headers=admin_headers,
        json={"message": "Summarize weld quality", "context_data": {"project_summary": {}}},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert "Mock Response" in body["message"]["content"]
    assert body["message"]["role"] == "assistant"


def test_metrics_requires_authentication(client):
    response = client.get("/metrics")
    assert response.status_code == 401
    assert response.headers["WWW-Authenticate"] == "Bearer"


def test_metrics_rejects_a_non_admin_token(client, make_user):
    _, headers = make_user(role="inspector")
    assert client.get("/metrics", headers=headers).status_code == 401


def test_metrics_returns_prometheus_text_for_admins(client, admin_headers):
    response = client.get("/metrics", headers=admin_headers)
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/plain")
    body = response.text
    assert "# TYPE mpdms_database_up gauge" in body
    assert "mpdms_database_up 1.0" in body
    assert "mpdms_users_total" in body


def test_metrics_accepts_a_scraper_token(client, monkeypatch):
    monkeypatch.setenv("METRICS_TOKEN", "scrape-token")
    assert client.get("/metrics").status_code == 401
    assert (
        client.get(
            "/metrics", headers={"Authorization": "Bearer wrong-token"}
        ).status_code
        == 401
    )
    response = client.get(
        "/metrics", headers={"Authorization": "Bearer scrape-token"}
    )
    assert response.status_code == 200
    assert "mpdms_database_up" in response.text
