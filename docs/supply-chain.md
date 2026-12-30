# Supply-chain hardening (OPS-001)

## Python dependency lockfile

`backend/requirements.in` is the human-edited input (the legacy unpinned
`requirements.txt` remains for compatibility with existing local bootstrap
scripts). `backend/requirements.lock` is the **hashed, fully resolved** lockfile
used by Docker and CI:

```powershell
# Regenerate after editing requirements.in (uv 0.11+; Python 3.11 target)
uv pip compile backend/requirements.in --generate-hashes --python-version 3.11 \
  --no-header -o backend/requirements.lock

# Install exactly as Docker/CI does (hash mismatch fails)
pip install --require-hashes -r backend/requirements.lock
```

The lockfile contains transitive dependencies, exact versions and SHA-256
hashes; `backend/Dockerfile` installs it with `--require-hashes --no-cache-dir`.

## Base images

- `backend/Dockerfile`: `python:3.11-slim-bookworm`
- `frontend/Dockerfile`: build `node:18.20-alpine`, serve `nginx:1.27-alpine`
- `docker-compose.yml`: `postgres:16` (matches CI migration/PostgreSQL jobs),
  `nginx:1.27-alpine`
- `deploy/docker-compose.yml`: `postgres:16`, `nginx:1.27-alpine`,
  `certbot/certbot:v3.2.0`

Pin to a digest (`@sha256:...`) in release environments if registry tag
mutation must be prevented; tags here avoid floating `latest`/`stable`/`alpine`
references.

## CI supply-chain gates (`.github/workflows/deploy.yml`)

- Python dependencies installed from `backend/requirements.lock` with
  `--require-hashes`; pip cache key tracks the lockfile.
- **gitleaks** secret scan (`gitleaks/gitleaks-action@v2`) in the security job.
- **pip-audit** against `backend/requirements.lock --strict` for Python
  vulnerabilities; `npm audit --omit=dev --audit-level=high` for frontend
  runtime dependencies.
- **CodeQL** analysis remains enabled for Python/JavaScript.
- Backend coverage floor raised to **65%** (current Wave C/D coverage is above
  70%); E2E, perf/load/EXPLAIN and deterministic QA-plugin checks remain required.

## Exceptions / follow-ups

- Audited findings and explicit CI allowlists are documented in
  [`security-exceptions.md`](security-exceptions.md):
  - Python lock: `PYSEC-2026-1325` (`ecdsa`) and `PYSEC-2026-4298`
    (`python-jose`) are ignored in CI with mitigations (HS256-only explicit
    algorithms; no ECDSA/asymmetric keys).
  - Frontend production audit: `react-router-dom 6.x` advisories are allowlisted
    in `frontend/scripts/audit_gate.js`; upgrading to v7 is a breaking Node 20
    migration. Dev-only build/test chains were moved to `devDependencies` and
    compatible `npm audit fix` updates were applied.
- Local `backend/requirements.txt` is intentionally left unpinned for developer
  convenience and legacy docs; production/Docker/CI use the lockfile. Update
  docs/scripts to the lockfile when touching bootstrap flows.
- Base images are pinned by version tag, not digest; switch release tags to
  digests when the registry mirror is finalized.
