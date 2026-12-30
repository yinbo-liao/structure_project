# Security audit exceptions (OPS-001)

Every exception below is time-boxed, has a documented mitigation, and is
configured explicitly in CI (or the local audit gate). New high/critical
findings fail CI unless added here with an owner/expiry.

## Python (`pip-audit -r backend/requirements.lock --strict`)

| Advisory | Package | Why accepted | Mitigation / review trigger |
|---|---|---|---|
| `PYSEC-2026-1325` | `ecdsa==0.19.2` | Minerva timing attack in signing APIs; `ecdsa` is a transitive dependency of `python-jose` and upstream has no planned fix. The app only issues/verifies **HS256** JWTs via `python-jose`/`cryptography`; no ECDSA signing/key exchange is used. | `auth.py` passes explicit `algorithms=[ALGORITHM]` (`HS256`) to `jwt.decode`; keys are symmetric only. Re-evaluate if asymmetric JWT signing or ECDSA is introduced, or switch to a maintained JWT library (PyJWT) in a future dependency PR. |
| `PYSEC-2026-4298` | `python-jose==3.5.0` | HMAC initialization accepts DER public keys without PEM/SSH armor when algorithms are not restricted. The app explicitly pins `algorithms=["HS256"]` and uses a symmetric `SECRET_KEY`; no public-key input is accepted. | Keep `algorithms=[ALGORITHM]` on every decode; monitor `python-jose` releases and upgrade as soon as a fixed version exists. |

CI uses:

```bash
pip-audit -r backend/requirements.lock --strict \
  --ignore-vuln PYSEC-2026-1325 --ignore-vuln PYSEC-2026-4298
```

## Frontend (`npm audit --omit=dev` via `frontend/scripts/audit_gate.js`)

After moving build/test tooling (`react-scripts`, TypeScript, ESLint/Jest/types,
Testing Library) to `devDependencies` and running compatible `npm audit fix`,
the production audit has one high finding chain: `react-router-dom 6.20.1` pulls
`react-router 6.x`, whose fix is the breaking v7 major (`react-router-dom@7.18.8`)
requiring a Node 20+ migration. The advisories below are allowlisted in
`frontend/scripts/audit_gate.js`:

| Advisory | Package | Why accepted | Mitigation / review trigger |
|---|---|---|---|
| `GHSA-wrjc-x8rr-h8h6` | `react-router` 6.x | Client-side `<Link>`/`useNavigate` open-redirect hardening. Routes/redirect targets in this app are static (`/login`, `/projects`, `/dashboard`, fixed project paths); no user-controlled external redirect paths are constructed. | Audit any new `navigate()`/`<Link>` target supplied by query/API data; plan the React Router v7 + Node 20 migration before adding SSR or dynamic external redirects. |
| `GHSA-337j-9hxr-rhxg` | `react-router` 6.x | SSR hydration `deserializeErrors()` constructor injection; this is a browser SPA build with no React Router SSR hydration. | Do not enable React Router SSR/framework mode on this version. |
| `GHSA-7m2v-44vx-v55w` | `react-router` 6.x | Tab-character normalization bypass for `redirect()`; app does not call `redirect()` with untrusted paths. | Review any future loader/action `redirect()` usage; upgrade in the same migration. |
| `GHSA-x8j4-g9rr-8j87` | `react-router` 6.x | ReDoS in trailing-slash `matchPath`/`matchRoutes`; route patterns are static and bounded, not user-supplied. | Keep route patterns static; re-evaluate before adding dynamic route patterns. |

The audit gate fails on any high/critical finding whose advisory IDs are not in
its allowlist. Both audit commands are run in CI's security job.
