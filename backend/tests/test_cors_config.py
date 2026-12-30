"""CORS allowlist resolution.

Production must not silently fall back to localhost origins when
ALLOW_ORIGINS is unset, and a wildcard must never be combined with
allow_credentials=True.
"""
from app.main import resolve_allow_origins


def test_development_defaults_include_local_frontend_origins():
    origins = resolve_allow_origins("development", None)
    assert "http://localhost:5000" in origins
    assert "http://127.0.0.1:5000" in origins


def test_production_without_allow_origins_disables_cross_origin():
    assert resolve_allow_origins("production", None) == []
    assert resolve_allow_origins("production", "") == []


def test_explicit_origins_are_parsed_and_trimmed():
    origins = resolve_allow_origins("production", "https://qa.example.com, https://admin.example.com ")
    assert origins == ["https://qa.example.com", "https://admin.example.com"]


def test_wildcard_is_dropped():
    assert resolve_allow_origins("production", "*") == []
    assert resolve_allow_origins("production", "*,https://qa.example.com") == ["https://qa.example.com"]
