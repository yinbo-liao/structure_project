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


def _make_request(peer, forwarded_for=None):
    from starlette.requests import Request

    headers = []
    if forwarded_for is not None:
        headers.append((b"x-forwarded-for", forwarded_for.encode("ascii")))
    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": "GET",
        "scheme": "http",
        "path": "/",
        "raw_path": b"/",
        "query_string": b"",
        "root_path": "",
        "headers": headers,
        "client": (peer, 12345),
        "server": ("testserver", 80),
    }
    return Request(scope)


def test_client_ip_ignores_spoofed_forwarded_for_from_untrusted_peer(monkeypatch):
    from app.rate_limit import client_key, resolve_client_ip

    monkeypatch.setenv("TRUSTED_PROXIES", "10.0.0.0/8,127.0.0.1")
    request = _make_request("203.0.113.9", "1.2.3.4")
    assert resolve_client_ip(request) == "203.0.113.9"
    assert client_key("login", request) == "login:203.0.113.9"


def test_client_ip_uses_rightmost_untrusted_hop_behind_trusted_proxy(monkeypatch):
    from app.rate_limit import resolve_client_ip

    monkeypatch.setenv("TRUSTED_PROXIES", "10.0.0.0/8,127.0.0.1")
    # Client-supplied leftmost value is ignored; the nearest untrusted hop is
    # what nginx appended before forwarding to the API.
    request = _make_request("10.1.2.3", "1.2.3.4, 198.51.100.5")
    assert resolve_client_ip(request) == "198.51.100.5"
    request_direct = _make_request("10.1.2.3", "198.51.100.7")
    assert resolve_client_ip(request_direct) == "198.51.100.7"
    assert resolve_client_ip(_make_request("10.1.2.3")) == "10.1.2.3"


def test_login_limiter_ignores_spoofed_x_forwarded_for_headers(client):
    payload = {"username": "nobody@example.test", "password": "wrong"}
    for index in range(5):
        response = client.post(
            "/api/v1/login",
            headers={"X-Forwarded-For": f"198.51.100.{index + 1}"},
            json=payload,
        )
        assert response.status_code == 401
    blocked = client.post(
        "/api/v1/login",
        headers={"X-Forwarded-For": "203.0.113.200"},
        json=payload,
    )
    assert blocked.status_code == 429
    assert blocked.headers["Retry-After"]


class _FakeRedis:
    def __init__(self):
        self.windows = {}

    def eval(self, script, numkeys, key, now, window, limit, member):
        hits = [t for t in self.windows.get(key, []) if t > now - window]
        if len(hits) >= limit:
            self.windows[key] = hits
            return 0
        hits.append(now)
        self.windows[key] = hits
        return 1

    def keys(self, pattern):
        prefix = pattern.rstrip("*")
        return [key for key in list(self.windows) if key.startswith(prefix)]

    def delete(self, *keys):
        for key in keys:
            self.windows.pop(key, None)


def test_shared_limiter_is_consistent_across_instances_with_redis(monkeypatch):
    from app import cache
    from app.rate_limit import SharedSlidingWindowLimiter

    fake = _FakeRedis()
    monkeypatch.setattr(cache, "get_redis_client", lambda: fake)
    worker_a = SharedSlidingWindowLimiter()
    worker_b = SharedSlidingWindowLimiter()
    assert worker_a.allow("verify:ip", 2) is True
    assert worker_b.allow("verify:ip", 2) is True
    assert worker_a.allow("verify:ip", 2) is False
    worker_a.reset()
    assert worker_b.allow("verify:ip", 2) is True


def test_shared_limiter_falls_back_to_memory_when_redis_errors(monkeypatch):
    from app import cache
    from app.rate_limit import SharedSlidingWindowLimiter

    class BrokenRedis:
        def eval(self, *args, **kwargs):
            raise RuntimeError("redis down")

        def keys(self, pattern):
            raise RuntimeError("redis down")

        def delete(self, *keys):
            raise RuntimeError("redis down")

    monkeypatch.setattr(cache, "get_redis_client", lambda: BrokenRedis())
    limiter = SharedSlidingWindowLimiter()
    assert limiter.allow("fallback:ip", 1) is True
    assert limiter.allow("fallback:ip", 1) is False
