# ADR 0001 — HttpOnly session cookie with double-submit CSRF

- Status: Accepted
- Date: 2026-12-30
- Scope: SEC-003

## Decision

Browser sessions use an **HttpOnly** session cookie (`mpdms_session`) set by
`POST /api/v1/login` (and `/token`, `/refresh`). The existing JWT access token
remains in the response body and is accepted via `Authorization: Bearer` for
API clients, scripts, and the backend test suite; the browser frontend no
longer stores or reads it from `localStorage` or attaches a Bearer header.

The session cookie is:

- `HttpOnly` so JavaScript/XSS cannot read the credential;
- `Secure` in production (or when `SESSION_COOKIE_SECURE=true` or the request
  is HTTPS);
- `SameSite=Lax` by default (`SESSION_COOKIE_SAMESITE=strict` is supported);
- lifetime = 30 minutes, aligned with `ACCESS_TOKEN_EXPIRE_MINUTES`.

State-changing requests authenticated **by cookie** (`POST`, `PUT`, `PATCH`,
`DELETE`) must present the double-submit header `X-CSRF-Token` matching the
readable `mpdms_csrf` cookie. The frontend Axios interceptor adds that header
from the cookie; login/token endpoints are unauthenticated and exempt.
Explicit `Authorization: Bearer` requests are the API-client compatibility
path and do not require the CSRF header. Logout and password-change still
revoke the token via `token_version`, so a captured cookie stops working after
revocation. `POST /api/v1/logout` clears both cookies.

`GET /api/v1/verify-token` creates a CSRF cookie for legacy sessions that have
a valid session cookie but no CSRF cookie yet.

## Rationale

- Removes the long-lived session credential from `localStorage`, reducing
  impact of XSS/supply-chain script compromise.
- Double-submit token works with the existing CORS setup (`allow_credentials`
  + explicit origins) without server-side CSRF session state; it is checked
  only for cookie-authenticated unsafe methods.
- Keeping Bearer compatibility avoids breaking API clients, scripts, and the
  existing test suite while the browser moves to cookies.
- Using `SameSite=Lax` preserves top-level navigation while the CSRF token
  blocks cross-site form/fetch mutations.

## Configuration

| Variable | Default | Purpose |
|---|---|---|
| `SESSION_COOKIE_NAME` | `mpdms_session` | HttpOnly session cookie name |
| `CSRF_COOKIE_NAME` | `mpdms_csrf` | Readable double-submit CSRF cookie |
| `SESSION_COOKIE_SECURE` | production/HTTPS auto | Force `Secure` cookie attribute |
| `SESSION_COOKIE_SAMESITE` | `lax` | `lax` or `strict` |

CORS must allow the frontend origin with credentials and the
`X-CSRF-Token` header (see `backend/app/main.py`).

## Trade-offs / follow-ups

- CSRF uses a non-HttpOnly cookie by design (double-submit); it is not a
  credential on its own.
- Cross-site deployments where frontend and API are on different sites must
  align `SESSION_COOKIE_SAMESITE` (and typically use HTTPS) or proxy the API
  under the same site.
- Short-lived cookie refresh is explicit (`POST /api/v1/refresh`, CSRF
  protected); no silent refresh loop is implemented here.
