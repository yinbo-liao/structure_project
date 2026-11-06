"""Rate-limit gates for login, token verification, and AI endpoints."""


def test_login_rate_limit_returns_429_after_burst(client):
    payload = {"username": "nobody@example.test", "password": "wrong"}
    for _ in range(5):
        assert client.post("/api/v1/login", json=payload).status_code == 401

    blocked = client.post("/api/v1/login", json=payload)
    assert blocked.status_code == 429
    assert blocked.headers["Retry-After"]


def test_verify_token_rate_limit(monkeypatch, client, admin_headers):
    monkeypatch.setenv("AUTH_VERIFY_RATE_LIMIT", "2")
    for _ in range(2):
        assert client.get("/api/v1/verify-token", headers=admin_headers).status_code == 200

    blocked = client.get("/api/v1/verify-token", headers=admin_headers)
    assert blocked.status_code == 429


def test_ai_chat_rate_limit(monkeypatch, client, admin_headers):
    monkeypatch.setenv("AI_RATE_LIMIT", "2")
    payload = {
        "message": "hello",
        "messages": [{"role": "user", "content": "hello"}],
    }
    for _ in range(2):
        response = client.post("/api/v1/ai/chat", headers=admin_headers, json=payload)
        assert response.status_code == 200, response.text

    blocked = client.post("/api/v1/ai/chat", headers=admin_headers, json=payload)
    assert blocked.status_code == 429


def test_assistant_rate_limit(monkeypatch, client, admin_headers, make_project):
    monkeypatch.setenv("AI_ASSISTANT_RATE_LIMIT", "2")
    project = make_project()
    payload = {"project_id": project["id"], "message": "how many joints are there?"}
    for _ in range(2):
        response = client.post(
            "/api/v1/ai/assistant/chat", headers=admin_headers, json=payload
        )
        assert response.status_code == 200, response.text

    blocked = client.post(
        "/api/v1/ai/assistant/chat", headers=admin_headers, json=payload
    )
    assert blocked.status_code == 429


def test_limiter_allows_unlimited_when_disabled():
    from app.rate_limit import SlidingWindowLimiter

    limiter = SlidingWindowLimiter()
    for _ in range(100):
        assert limiter.allow("key", limit=0) is True
