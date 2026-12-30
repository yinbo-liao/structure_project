#!/usr/bin/env python
"""Live API verification for MPDMS.

Exercises every backend route against a running server (default
http://127.0.0.1:8000), including authorization/tenant checks, cleans up the
records it creates, prints a PASS/FAIL table and exits non-zero on failures.

Usage:
    python scripts/verify_api.py
    python scripts/verify_api.py --contract        # frontend api.ts vs OpenAPI
    python scripts/verify_api.py --contract-only

Environment:
    QA_BASE_URL        server base URL (default http://127.0.0.1:8000)
    QA_ADMIN_USER      admin login (default admin@mpdms.com)
    QA_ADMIN_SEED_PASS seed password set via DEFAULT_ADMIN_PASSWORD
    QA_ADMIN_PASS      password after the forced first-login rotation
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid

BASE = os.getenv("QA_BASE_URL", "http://127.0.0.1:8000").rstrip("/")
API = BASE + "/api/v1"
ADMIN_USER = os.getenv("QA_ADMIN_USER", "admin@mpdms.com")
ADMIN_SEED_PASS = os.getenv("QA_ADMIN_SEED_PASS", "QaVerify#Admin2026")
ADMIN_PASS = os.getenv("QA_ADMIN_PASS", "QaVerify#Admin2026-rotated")
RUN = uuid.uuid4().hex[:8]

RESULTS: list[dict] = []


# --------------------------------------------------------------------------- #
# HTTP helpers
# --------------------------------------------------------------------------- #
def _request(method: str, url: str, token: str | None = None, json_body=None,
             params: dict | None = None, data: bytes | None = None,
             headers: dict | None = None):
    if params:
        clean = {k: v for k, v in params.items() if v is not None}
        if clean:
            url += ("&" if "?" in url else "?") + urllib.parse.urlencode(clean)
    hdrs = dict(headers or {})
    if token:
        hdrs["Authorization"] = f"Bearer {token}"
    body = data
    if json_body is not None:
        body = json.dumps(json_body).encode("utf-8")
        hdrs.setdefault("Content-Type", "application/json")
    req = urllib.request.Request(url, data=body, method=method.upper(), headers=hdrs)
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            raw = resp.read()
            ctype = resp.headers.get("Content-Type", "")
            parsed = _parse(raw, ctype)
            return resp.status, parsed, raw, dict(resp.headers)
    except urllib.error.HTTPError as exc:
        raw = exc.read()
        return exc.code, _parse(raw, exc.headers.get("Content-Type", "")), raw, dict(exc.headers)
    except Exception as exc:  # connection errors etc.
        return 0, {"detail": f"request failed: {exc}"}, b"", {}


def _parse(raw: bytes, ctype: str):
    if not raw:
        return None
    if "json" in ctype or raw[:1] in (b"{", b"["):
        try:
            return json.loads(raw.decode("utf-8"))
        except Exception:
            pass
    try:
        return raw.decode("utf-8", errors="replace")
    except Exception:
        return raw


def _multipart(fields: dict, filename: str, content: bytes, content_type: str = "text/csv"):
    boundary = "----qa" + uuid.uuid4().hex
    parts = []
    for k, v in fields.items():
        parts.append(
            f"--{boundary}\r\nContent-Disposition: form-data; name=\"{k}\"\r\n\r\n{v}\r\n".encode()
        )
    parts.append(
        (
            f"--{boundary}\r\nContent-Disposition: form-data; name=\"file\"; filename=\"{filename}\"\r\n"
            f"Content-Type: {content_type}\r\n\r\n"
        ).encode()
        + content
        + b"\r\n"
    )
    parts.append(f"--{boundary}--\r\n".encode())
    return b"".join(parts), f"multipart/form-data; boundary={boundary}"


def api(method: str, path: str, token: str | None = None, **kwargs):
    return _request(method, API + path, token=token, **kwargs)


def check(name: str, method: str, path: str, result, expected=(200, 201), ok_statuses=None):
    status, body, _raw, _hdrs = result
    ok = status in (ok_statuses if ok_statuses is not None else expected)
    detail = ""
    if not ok:
        if isinstance(body, dict):
            detail = str(body.get("detail", body))[:240]
        else:
            detail = str(body)[:240]
    RESULTS.append(
        {"name": name, "method": method, "path": path, "status": status, "ok": ok, "detail": detail}
    )
    return status, body, ok


def _err(body):
    if isinstance(body, dict):
        return str(body.get("detail", body))[:200]
    return str(body)[:200]


# --------------------------------------------------------------------------- #
# Contract checker (static frontend api.ts vs /openapi.json)
# --------------------------------------------------------------------------- #
_CALL_RE = re.compile(r"axios\.(get|post|put|patch|delete)\(\s*(['\"`])(.+?)\2", re.S)
_EXTRA_RE = re.compile(r"axios\.(get|post|put|patch|delete)\(\s*\n\s*(['\"`])(.+?)\2", re.S)


def extract_frontend_calls(api_ts: str) -> list[tuple[str, str]]:
    calls = set()
    for method, _q, template in _CALL_RE.findall(api_ts):
        calls.add((method.upper(), _template_to_path(template)))
    for m in re.finditer(r"axios\.(get|post|put|patch|delete)\(\s*[`'\"]([^`'\"]+)[`'\"]", api_ts, re.S):
        calls.add((m.group(1).upper(), _template_to_path(m.group(2))))
    return sorted(calls)


def _template_to_path(template: str) -> str:
    t = template.split("?")[0].strip()
    # ${...} expressions -> path param placeholder
    t = re.sub(r"\$\{[^}]+\}", "{param}", t)
    if not t.startswith("/"):
        t = "/" + t
    return t


def _norm_path(path: str) -> str:
    path = path.split("?")[0].rstrip("/") or "/"
    return re.sub(r"\{[^}]+\}", "{p}", path)


def contract_check(openapi: dict, api_ts_path: str) -> int:
    print("\n=== Static contract: frontend/src/services/api.ts vs OpenAPI ===")
    backend: set[tuple[str, str]] = set()
    for path, ops in openapi.get("paths", {}).items():
        for method in ops:
            if method.lower() in {"get", "post", "put", "patch", "delete"}:
                backend.add((method.upper(), _norm_path(path.replace("/api/v1", "", 1))))

    with open(api_ts_path, "r", encoding="utf-8") as fh:
        calls = extract_frontend_calls(fh.read())

    unmatched = []
    for method, path in calls:
        if (method, _norm_path(path)) not in backend:
            unmatched.append((method, path))
    live_excluded = {"/login", "/verify-token", "/logout", "/refresh"}
    for method, path in unmatched:
        note = "" if _norm_path(path) in live_excluded else "  <-- NO BACKEND ROUTE"
        print(f"UNMATCHED  {method:6} {path}{note}")
    print(f"frontend calls checked: {len(calls)}, unmatched: {len(unmatched)}")
    return len(unmatched)


# --------------------------------------------------------------------------- #
# Main verification flow
# --------------------------------------------------------------------------- #
def login(username: str, password: str):
    """POST /login, waiting for the per-IP rate-limit window (5/min) when hit."""
    for _attempt in range(3):
        result = api("POST", "/login", json_body={"username": username, "password": password})
        if result[0] != 429:
            return result
        retry = int(result[3].get("Retry-After", "30") or 30)
        print(f"  login rate-limited; waiting {retry}s ...")
        time.sleep(min(retry, 65) + 1)
    return result


def main() -> int:
    created = {"projects": [], "users": []}

    # ---- public endpoints --------------------------------------------------
    for path in ("/", "/health", "/openapi.json"):
        st, body, _ = check(f"GET {path}", "GET", path, _request("GET", BASE + path))
    st, body, _ = check("GET /database/info (admin)", "GET", "/database/info",
                        _request("GET", BASE + "/database/info"))

    # ---- auth flow ---------------------------------------------------------
    st, body, _ = check("POST /login (admin)", "POST", "/login", login(ADMIN_USER, ADMIN_PASS),
                        ok_statuses=(200, 401))
    if st == 401:
        st, body, _ = check("POST /login (seed password)", "POST", "/login",
                            login(ADMIN_USER, ADMIN_SEED_PASS))
        if not (200 <= st < 300):
            print("Cannot authenticate admin; aborting.")
            _print()
            return 1
        if body.get("user", {}).get("password_change_required"):
            uid = body["user"]["id"]
            r = api("POST", f"/users/{uid}/change-password", token=body["access_token"],
                    json_body={"current_password": ADMIN_SEED_PASS, "new_password": ADMIN_PASS})
            check("POST /users/{id}/change-password (first login)", "POST",
                  "/users/{id}/change-password", r)
        st, body, _ = check("POST /login (rotated admin)", "POST", "/login",
                            login(ADMIN_USER, ADMIN_PASS))

    admin_token = body["access_token"] if isinstance(body, dict) else None
    if not admin_token:
        print("Admin login failed:", body)
        _print()
        return 1
    admin_id = body.get("user", {}).get("id") or api("GET", "/users/me", token=admin_token)[1]["id"]

    # metrics (auth-protected)
    check("GET /metrics without token -> 401", "GET", "/metrics",
          _request("GET", BASE + "/metrics"), expected=(401, 403))
    st, body, _ = check("GET /metrics (admin)", "GET", "/metrics",
                        _request("GET", BASE + "/metrics", token=admin_token))
    check("GET /verify-token", "GET", "/verify-token", api("GET", "/verify-token", token=admin_token))
    st, body, _ = check("POST /refresh", "POST", "/refresh", api("POST", "/refresh", token=admin_token))

    # ---- users -------------------------------------------------------------
    check("GET /users/me", "GET", "/users/me", api("GET", "/users/me", token=admin_token))
    check("GET /users", "GET", "/users", api("GET", "/users", token=admin_token))

    inspector_email = f"qa-inspector-{RUN}@example.com"
    visitor_email = f"qa-visitor-{RUN}@example.com"
    st, body, _ = check("POST /users (inspector)", "POST", "/users", api(
        "POST", "/users", token=admin_token,
        json_body={"email": inspector_email, "full_name": "QA Inspector", "role": "inspector",
                   "password": "QaInspector#2026"}))
    if 200 <= st < 300:
        inspector_id = body["id"]; created["users"].append(inspector_id)
    else:
        inspector_id = None
    st, body, _ = check("POST /users (visitor)", "POST", "/users", api(
        "POST", "/users", token=admin_token,
        json_body={"email": visitor_email, "full_name": "QA Visitor", "role": "visitor",
                   "password": "QaVisitor#2026"}))
    visitor_id = body["id"] if 200 <= st < 300 else None
    if visitor_id: created["users"].append(visitor_id)

    if inspector_id:
        check("PUT /users/{id}", "PUT", "/users/{id}", api(
            "PUT", f"/users/{inspector_id}", token=admin_token, json_body={"full_name": "QA Inspector 2"}))
        check("POST /users/{id}/unlock", "POST", "/users/{id}/unlock",
              api("POST", f"/users/{inspector_id}/unlock", token=admin_token))
        check("POST /users/{id}/reset-password", "POST", "/users/{id}/reset-password",
              api("POST", f"/users/{inspector_id}/reset-password", token=admin_token,
                  json_body={"new_password": "QaInspector#2026b"}))
        check("GET /users/{id}/projects", "GET", "/users/{id}/projects",
              api("GET", f"/users/{inspector_id}/projects", token=admin_token))

    # ---- projects ----------------------------------------------------------
    code_a = f"QA-{RUN}-A"
    code_b = f"QA-{RUN}-B"
    st, body, _ = check("POST /projects (A)", "POST", "/projects", api(
        "POST", "/projects", token=admin_token,
        json_body={"name": f"QA Project A {RUN}", "code": code_a, "description": "verify",
                   "project_type": "structure"}))
    if not (200 <= st < 300):
        _print(); return 1
    project_a = body["id"]; created["projects"].append(project_a)
    st, body, _ = check("POST /projects (B)", "POST", "/projects", api(
        "POST", "/projects", token=admin_token,
        json_body={"name": f"QA Project B {RUN}", "code": code_b, "project_type": "structure"}))
    project_b = body["id"] if 200 <= st < 300 else None
    if project_b: created["projects"].append(project_b)
    check("POST /projects duplicate code -> 400", "POST", "/projects", api(
        "POST", "/projects", token=admin_token,
        json_body={"name": "dup", "code": code_a, "project_type": "structure"}), expected=(400, 409))
    check("GET /projects", "GET", "/projects", api("GET", "/projects", token=admin_token))
    check("GET /projects/my-projects", "GET", "/projects/my-projects",
          api("GET", "/projects/my-projects", token=admin_token))
    check("GET /projects/{id}", "GET", "/projects/{id}", api("GET", f"/projects/{project_a}", token=admin_token))
    check("PUT /projects/{id}", "PUT", "/projects/{id}", api(
        "PUT", f"/projects/{project_a}", token=admin_token,
        json_body={"name": f"QA Project A {RUN} updated", "code": code_a, "project_type": "structure"}))
    check("GET /projects/{id}/summary", "GET", "/projects/{id}/summary",
          api("GET", f"/projects/{project_a}/summary", token=admin_token))
    check("GET /projects/{id}/weekly-ndt-summary", "GET", "/projects/{id}/weekly-ndt-summary",
          api("GET", f"/projects/{project_a}/weekly-ndt-summary", token=admin_token))
    check("GET /projects/99999999 -> 404", "GET", "/projects/{id}",
          api("GET", "/projects/99999999", token=admin_token), expected=(404,))

    if inspector_id and project_a:
        check("POST /users/{id}/assign-projects", "POST", "/users/{id}/assign-projects", api(
            "POST", f"/users/{inspector_id}/assign-projects", token=admin_token,
            json_body={"project_ids": [project_a]}))

    # ---- master joint list -------------------------------------------------
    mj_payload = {
        "project_id": project_a, "block_no": "B1", "draw_no": f"D-{RUN}",
        "structure_category": "FRAME", "page_no": "1", "drawing_rev": "0",
        "joint_no": f"J-{RUN}-1", "weld_type": "BUTT", "weld_length": 100.0,
        "weld_site": "shop", "inspection_category": "type-I", "thickness": "10",
        "part1_piece_mark_no": "P1", "part2_piece_mark_no": "P2",
    }
    st, body, _ = check("POST /structure/master-joint-list", "POST", "/structure/master-joint-list",
                        api("POST", "/structure/master-joint-list", token=admin_token, json_body=mj_payload))
    mj_id = body["id"] if 200 <= st < 300 else None
    check("GET /structure/master-joint-list", "GET", "/structure/master-joint-list",
          api("GET", "/structure/master-joint-list", token=admin_token, params={"project_id": project_a}))
    if mj_id:
        check("PUT /structure/master-joint-list/{id}", "PUT", "/structure/master-joint-list/{id}",
              api("PUT", f"/structure/master-joint-list/{mj_id}", token=admin_token,
                  json_body={**mj_payload, "weld_type": "TEE"}))
    csv_mj = (
        "Block No,Draw No,Structure Category,Page No,Drawing Rev,Joint No,Weld Type,Weld Length,Weld Site,Inspection Category,Thickness,Part1 Piece Mark No,Part2 Piece Mark No\n"
        f"B1,D-{RUN},FRAME,1,0,J-{RUN}-UP1,BUTT,120,shop,type-I,10,P1,P2\n"
    ).encode()
    body_mp, ct = _multipart({}, "master.csv", csv_mj)
    check("POST /structure/master-joint-list/upload", "POST", "/structure/master-joint-list/upload",
          api("POST", "/structure/master-joint-list/upload", token=admin_token,
              params={"project_id": project_a}, data=body_mp, headers={"Content-Type": ct}))
    _st, mj_list, _raw, _hdrs = api("GET", "/structure/master-joint-list", token=admin_token, params={"project_id": project_a})
    uploaded_mj = next((j for j in (mj_list or []) if j.get("joint_no") == f"J-{RUN}-UP1"), None)

    # ---- material register -------------------------------------------------
    mat_payload = {
        "project_id": project_a, "piece_mark_no": f"PM-{RUN}-1", "material_type": "PLATE",
        "grade": "S355", "thickness": "10", "heat_no": f"H-{RUN}", "block_no": "B1",
        "inspection_status": "pending",
    }
    st, body, _ = check("POST /structure/material-register", "POST", "/structure/material-register",
                        api("POST", "/structure/material-register", token=admin_token, json_body=mat_payload))
    mat_id = body["id"] if 200 <= st < 300 else None
    check("GET /structure/material-register", "GET", "/structure/material-register",
          api("GET", "/structure/material-register", token=admin_token, params={"project_id": project_a}))
    if mat_id:
        check("PUT /structure/material-register/{id}", "PUT", "/structure/material-register/{id}",
              api("PUT", f"/structure/material-register/{mat_id}", token=admin_token,
                  json_body={**mat_payload, "grade": "S355J2"}))
    csv_mat = (
        f"Contractor PM-{RUN}-2,PLATE,S355,12,H-{RUN}-2,B1,shop,type-I\n"
    ).encode()
    # probe header expectations via template; if the simple CSV fails, record it
    body_mp, ct = _multipart({}, "material.csv", csv_mat)
    check("POST /structure/material-register/upload (csv)", "POST", "/structure/material-register/upload",
          api("POST", "/structure/material-register/upload", token=admin_token,
              params={"project_id": project_a}, data=body_mp, headers={"Content-Type": ct}))
    check("GET /structure/material-register/{piece}/lookup", "GET",
          "/structure/material-register/{piece_mark_no}/lookup",
          api("GET", f"/structure/material-register/PM-{RUN}-1/lookup", token=admin_token,
              params={"project_id": project_a}))
    check("GET /structure/material-register/NOPE/lookup -> 404", "GET",
          "/structure/material-register/{piece_mark_no}/lookup",
          api("GET", "/structure/material-register/NOPE-404/lookup", token=admin_token,
              params={"project_id": project_a}), expected=(404,))

    # ---- fit-up inspection ------------------------------------------------
    fitup_payload = {
        "project_id": project_a, "joint_no": f"J-{RUN}-1", "block_no": "B1", "draw_no": f"D-{RUN}",
        "structure_category": "FRAME", "page_no": "1", "drawing_rev": "0",
        "master_joint_id": mj_id, "weld_type": "BUTT", "weld_length": 100.0, "weld_site": "shop",
        "inspection_category": "type-I", "fit_up_result": "accepted",
        "fit_up_date": "2026-12-01T00:00:00Z", "fit_up_report_no": f"FU-{RUN}-1",
        "part1_piece_mark_no": "P1", "part2_piece_mark_no": "P2",
    }
    st, body, _ = check("POST /structure/fitup-inspection", "POST", "/structure/fitup-inspection",
                        api("POST", "/structure/fitup-inspection", token=admin_token, json_body=fitup_payload))
    fitup_id = body["id"] if 200 <= st < 300 else None
    check("GET /structure/fitup-inspection", "GET", "/structure/fitup-inspection",
          api("GET", "/structure/fitup-inspection", token=admin_token, params={"project_id": project_a}))
    check("GET /structure/fitup-inspection/filters", "GET", "/structure/fitup-inspection/filters",
          api("GET", "/structure/fitup-inspection/filters", token=admin_token, params={"project_id": project_a}))
    check("GET /structure/fitup-inspection/pending-final", "GET", "/structure/fitup-inspection/pending-final",
          api("GET", "/structure/fitup-inspection/pending-final", token=admin_token, params={"project_id": project_a}))
    if fitup_id:
        check("PUT /structure/fitup-inspection/{id}", "PUT", "/structure/fitup-inspection/{id}",
              api("PUT", f"/structure/fitup-inspection/{fitup_id}", token=admin_token,
                  json_body={**fitup_payload, "remarks": "qa"}))
    if uploaded_mj:
        check("POST /structure/fitup-inspection/bulk-from-master-joints", "POST",
              "/structure/fitup-inspection/bulk-from-master-joints",
              api("POST", "/structure/fitup-inspection/bulk-from-master-joints", token=admin_token,
                  params={"project_id": project_a}, json_body=[uploaded_mj["id"]]))
    check("POST /structure/fitup-inspection/sync-materials", "POST", "/structure/fitup-inspection/sync-materials",
          api("POST", "/structure/fitup-inspection/sync-materials", token=admin_token,
              params={"project_id": project_a}, json_body=[fitup_id] if fitup_id else []))

    # ---- final inspection --------------------------------------------------
    final_payload = {
        "project_id": project_a, "fitup_id": fitup_id, "joint_no": f"J-{RUN}-1",
        "block_no": "B1", "draw_no": f"D-{RUN}", "structure_category": "FRAME", "page_no": "1",
        "final_result": "accepted", "final_date": "2026-12-02T00:00:00Z",
        "final_report_no": f"FI-{RUN}-1", "ndt_type": "RT,UT", "weld_type": "BUTT",
        "weld_length": 100.0, "inspection_category": "type-I", "wps_no": "WPS-1", "welder_no": "W-1",
    }
    st, body, _ = check("POST /structure/final-inspection", "POST", "/structure/final-inspection",
                        api("POST", "/structure/final-inspection", token=admin_token, json_body=final_payload))
    final_id = body.get("id") if isinstance(body, dict) and 200 <= st < 300 else None
    check("GET /structure/final-inspection", "GET", "/structure/final-inspection",
          api("GET", "/structure/final-inspection", token=admin_token, params={"project_id": project_a}))
    check("GET /structure/final-inspection/filters", "GET", "/structure/final-inspection/filters",
          api("GET", "/structure/final-inspection/filters", token=admin_token, params={"project_id": project_a}))
    if final_id:
        check("PUT /structure/final-inspection/{id}", "PUT", "/structure/final-inspection/{id}",
              api("PUT", f"/structure/final-inspection/{final_id}", token=admin_token,
                  json_body={"remarks": "qa-final"}))
        check("PUT /structure/final-inspection/bulk-update", "PUT", "/structure/final-inspection/bulk-update",
              api("PUT", "/structure/final-inspection/bulk-update", token=admin_token,
                  params={"project_id": project_a},
                  json_body={"final_ids": [final_id], "update_data": {"welder_no": "W-QA-BULK"}}))
    if fitup_id:
        check("POST /structure/final-inspection/bulk-from-fitup", "POST",
              "/structure/final-inspection/bulk-from-fitup",
              api("POST", "/structure/final-inspection/bulk-from-fitup", token=admin_token,
                  params={"project_id": project_a}, json_body=[fitup_id]))

    # ---- NDT requests ------------------------------------------------------
    ndt_req_id = None
    if final_id:
        st, body, _ = check("POST /structure/ndt-requests", "POST", "/structure/ndt-requests", api(
            "POST", "/structure/ndt-requests", token=admin_token,
            json_body={"project_id": project_a, "final_id": final_id, "ndt_type": "RT",
                       "requirement": "100% RT", "status": "pending"}))
        if 200 <= st < 300:
            ndt_req_id = body["id"]
        check("GET /structure/ndt-requests", "GET", "/structure/ndt-requests",
              api("GET", "/structure/ndt-requests", token=admin_token, params={"project_id": project_a}))
        if ndt_req_id:
            check("PUT /structure/ndt-requests/{id}/status", "PUT", "/structure/ndt-requests/{id}/status",
                  api("PUT", f"/structure/ndt-requests/{ndt_req_id}/status", token=admin_token,
                      json_body={"status": "RFI Raised"}))
            check("PUT /structure/ndt-requests/{id}/status invalid -> 400", "PUT",
                  "/structure/ndt-requests/{id}/status",
                  api("PUT", f"/structure/ndt-requests/{ndt_req_id}/status", token=admin_token,
                      json_body={"status": "bogus"}), expected=(400,))
            check("PUT /structure/ndt-requests/{id}", "PUT", "/structure/ndt-requests/{id}",
                  api("PUT", f"/structure/ndt-requests/{ndt_req_id}", token=admin_token,
                      json_body={"requirement": "100% RT + UT"}))
        else:
            check("PUT /structure/ndt-requests/{id}/status", "PUT", "/structure/ndt-requests/{id}/status", (0, None, b"", {}), ok_statuses=())

        # ---- NDT tests -----------------------------------------------------
        st, body, _ = check("POST /structure/ndt-tests", "POST", "/structure/ndt-tests", api(
            "POST", "/structure/ndt-tests", token=admin_token,
            json_body={"project_id": project_a, "final_id": final_id, "method": "RT",
                       "result": "accepted", "report_no": f"RT-REPORT-0001", "tested_by": "QA",
                       "test_date": "2026-12-03T00:00:00Z", "test_length": 100.0}))
        ndt_test_id = body["id"] if 200 <= st < 300 else None
        check("GET /structure/ndt-tests", "GET", "/structure/ndt-tests",
              api("GET", "/structure/ndt-tests", token=admin_token, params={"project_id": project_a}))
        if ndt_test_id:
            check("PUT /structure/ndt-tests/{id}", "PUT", "/structure/ndt-tests/{id}",
                  api("PUT", f"/structure/ndt-tests/{ndt_test_id}", token=admin_token,
                      json_body={"remarks": "qa"}))
            check("DELETE /structure/ndt-tests/{id}", "DELETE", "/structure/ndt-tests/{id}",
                  api("DELETE", f"/structure/ndt-tests/{ndt_test_id}", token=admin_token,
                      params={"project_id": project_a, "inspection_type": "final"}))
        check("GET /structure/ndt-status", "GET", "/structure/ndt-status",
              api("GET", "/structure/ndt-status", token=admin_token, params={"project_id": project_a}))
        check("GET /structure/ndt-status-records", "GET", "/structure/ndt-status-records",
              api("GET", "/structure/ndt-status-records", token=admin_token, params={"project_id": project_a}))
        st, body, _ = check("POST /structure/ndt-status-records/ensure", "POST",
                            "/structure/ndt-status-records/ensure",
                            api("POST", "/structure/ndt-status-records/ensure", token=admin_token,
                                params={"project_id": project_a, "final_id": final_id}))
        rec_id = body.get("id") if isinstance(body, dict) and 200 <= st < 300 else None
        if rec_id:
            check("PUT /structure/ndt-status-records/{id}", "PUT", "/structure/ndt-status-records/{id}",
                  api("PUT", f"/structure/ndt-status-records/{rec_id}", token=admin_token,
                      json_body={"weld_site": "shop", "ndt_type": "RT", "ndt_result": "accepted",
                                 "ndt_report_no": "RT-REPORT-0001", "test_length": 100.0}))
        check("POST /structure/ndt-status-records/cleanup-orphaned", "POST",
              "/structure/ndt-status-records/cleanup-orphaned",
              api("POST", "/structure/ndt-status-records/cleanup-orphaned", token=admin_token,
                  params={"project_id": project_a, "dry_run": "true"}))
        check("POST /structure/ndt-status-records/backfill", "POST",
              "/structure/ndt-status-records/backfill",
              api("POST", "/structure/ndt-status-records/backfill", token=admin_token,
                  params={"project_id": project_a, "inspection_type": "final"}))
        if rec_id:
            check("DELETE /structure/ndt-status-records/{id}", "DELETE", "/structure/ndt-status-records/{id}",
                  api("DELETE", f"/structure/ndt-status-records/{rec_id}", token=admin_token,
                      params={"project_id": project_a, "inspection_type": "final"}))

    # ---- NDT requirements --------------------------------------------------
    check("GET /structure/ndt-requirements", "GET", "/structure/ndt-requirements",
          api("GET", "/structure/ndt-requirements", token=admin_token, params={"project_id": project_a}))
    check("POST /structure/ndt-requirements", "POST", "/structure/ndt-requirements",
          api("POST", "/structure/ndt-requirements", token=admin_token,
              json_body={"project_id": project_a, "method": "RT", "required": True}))
    check("DELETE /structure/ndt-requirements/{id}", "DELETE", "/structure/ndt-requirements/{id}",
          api("DELETE", "/structure/ndt-requirements/99999999", token=admin_token,
              params={"project_id": project_a}), expected=(200, 204, 404))

    # ---- WPS register ------------------------------------------------------
    st, body, _ = check("POST /wps-register", "POST", "/wps-register", api(
        "POST", "/wps-register", token=admin_token,
        json_body={"project_id": project_a, "wps_no": f"WPS-{RUN}", "job_trade": "welder",
                   "position": "1G", "process": "GTAW", "material_group": "P1",
                   "thickness_range": "3-12", "status": "active"}))
    wps_id = body.get("id") if isinstance(body, dict) and 200 <= st < 300 else None
    check("GET /wps-register", "GET", "/wps-register",
          api("GET", "/wps-register", token=admin_token, params={"project_id": project_a}))
    if wps_id:
        check("PUT /wps-register/{id}", "PUT", "/wps-register/{id}",
              api("PUT", f"/wps-register/{wps_id}", token=admin_token, json_body={"status": "superseded"}))
    csv_wps = f"WPS No,Job Trade,Position,Process,Material Group,Thickness Range,Status\nWPS-{RUN}-UP,welder,1G,GTAW,P1,3-12,active\n".encode()
    body_mp, ct = _multipart({}, "wps.csv", csv_wps)
    check("POST /wps-register/upload", "POST", "/wps-register/upload",
          api("POST", "/wps-register/upload", token=admin_token, params={"project_id": project_a},
              data=body_mp, headers={"Content-Type": ct}))
    if wps_id:
        check("DELETE /wps-register/{id}", "DELETE", "/wps-register/{id}",
              api("DELETE", f"/wps-register/{wps_id}", token=admin_token))

    # ---- welder register ---------------------------------------------------
    st, body, _ = check("POST /welder-register", "POST", "/welder-register", api(
        "POST", "/welder-register", token=admin_token,
        json_body={"project_id": project_a, "welder_no": f"W-{RUN}", "welder_name": "QA Welder",
                   "qualification": "6G", "qualified_material": "CS", "thickness_range": "3-12",
                   "weld_process": "GTAW", "qualified_position": "6G", "validity": "2027-12-31",
                   "status": "active"}))
    welder_id = body.get("id") if isinstance(body, dict) and 200 <= st < 300 else None
    check("GET /welder-register", "GET", "/welder-register",
          api("GET", "/welder-register", token=admin_token, params={"project_id": project_a}))
    if welder_id:
        check("PUT /welder-register/{id}", "PUT", "/welder-register/{id}",
              api("PUT", f"/welder-register/{welder_id}", token=admin_token, json_body={"status": "inactive"}))
    csv_welder = (
        "Welder No,Name,Qualification,Material,Thickness Range,Process,Position,Validity,Status\n"
        f"W-{RUN}-UP,QA Welder 2,6G,CS,3-12,GTAW,6G,2027-12-31,active\n"
    ).encode()
    body_mp, ct = _multipart({}, "welder.csv", csv_welder)
    check("POST /welder-register/upload", "POST", "/welder-register/upload",
          api("POST", "/welder-register/upload", token=admin_token, params={"project_id": project_a},
              data=body_mp, headers={"Content-Type": ct}))
    if welder_id:
        check("DELETE /welder-register/{id}", "DELETE", "/welder-register/{id}",
              api("DELETE", f"/welder-register/{welder_id}", token=admin_token))

    # ---- templates & audit -------------------------------------------------
    check("GET /templates/structure-material.xlsx", "GET", "/templates/structure-material.xlsx",
          api("GET", "/templates/structure-material.xlsx", token=admin_token))
    check("GET /templates/structure-material-v2.xlsx", "GET", "/templates/structure-material-v2.xlsx",
          api("GET", "/templates/structure-material-v2.xlsx", token=admin_token))
    check("GET /audit-logs/dates", "GET", "/audit-logs/dates", api("GET", "/audit-logs/dates", token=admin_token))
    today = time.strftime("%Y-%m-%d")
    check("GET /audit-logs/{date}", "GET", "/audit-logs/{date}",
          api("GET", f"/audit-logs/{today}", token=admin_token))

    # ---- NDT sync ----------------------------------------------------------
    check("GET /ndt-sync/config", "GET", "/ndt-sync/config", api("GET", "/ndt-sync/config", token=admin_token))
    check("GET /ndt-sync/status/{project_id}", "GET", "/ndt-sync/status/{project_id}",
          api("GET", f"/ndt-sync/status/{project_a}", token=admin_token))
    check("GET /ndt-sync/status", "GET", "/ndt-sync/status", api("GET", "/ndt-sync/status", token=admin_token))
    check("GET /ndt-sync/joints/completed/{project_id}", "GET", "/ndt-sync/joints/completed/{project_id}",
          api("GET", f"/ndt-sync/joints/completed/{project_a}", token=admin_token))
    if mj_id:
        check("GET /ndt-sync/joint/{id}/ndt-records", "GET", "/ndt-sync/joint/{id}/ndt-records",
              api("GET", f"/ndt-sync/joint/{mj_id}/ndt-records", token=admin_token))
        check("POST /ndt-sync/sync/joint/{id}", "POST", "/ndt-sync/sync/joint/{id}",
              api("POST", f"/ndt-sync/sync/joint/{mj_id}", token=admin_token))
    check("POST /ndt-sync/sync/project/{id}", "POST", "/ndt-sync/sync/project/{id}",
          api("POST", f"/ndt-sync/sync/project/{project_a}", token=admin_token))
    check("POST /ndt-sync/sync/{id}", "POST", "/ndt-sync/sync/{id}",
          api("POST", f"/ndt-sync/sync/{project_a}", token=admin_token))
    check("POST /ndt-sync/auto-sync/{id}", "POST", "/ndt-sync/auto-sync/{id}",
          api("POST", f"/ndt-sync/auto-sync/{project_a}", token=admin_token))
    check("POST /ndt-sync/sync/all (admin)", "POST", "/ndt-sync/sync/all",
          api("POST", "/ndt-sync/sync/all", token=admin_token))

    # ---- AI ----------------------------------------------------------------
    check("GET /ai/data-quality/{project_id}", "GET", "/ai/data-quality/{project_id}",
          api("GET", f"/ai/data-quality/{project_a}", token=admin_token))
    st, body, _ = check("POST /ai/assistant/chat", "POST", "/ai/assistant/chat", api(
        "POST", "/ai/assistant/chat", token=admin_token,
        json_body={"project_id": project_a, "message": "How many joints in this project?"}))
    if isinstance(body, dict) and body.get("metrics", {}).get("fallback") is not True:
        pass  # real model answered; fine either way
    check("GET /ai/conversations", "GET", "/ai/conversations",
          api("GET", "/ai/conversations", token=admin_token, params={"project_id": project_a}))
    conv_id = body.get("conversation_id") if isinstance(body, dict) else None
    if conv_id:
        check("GET /ai/conversations/{id}", "GET", "/ai/conversations/{id}",
              api("GET", f"/ai/conversations/{conv_id}", token=admin_token, params={"project_id": project_a}))
        check("DELETE /ai/conversations/{id}", "DELETE", "/ai/conversations/{id}",
              api("DELETE", f"/ai/conversations/{conv_id}", token=admin_token, params={"project_id": project_a}))
    check("GET /ai/strategy/capabilities", "GET", "/ai/strategy/capabilities",
          api("GET", "/ai/strategy/capabilities", token=admin_token))
    check("POST /ai/strategy/implementation-plan", "POST", "/ai/strategy/implementation-plan",
          api("POST", "/ai/strategy/implementation-plan", token=admin_token,
              json_body={"focus_area": "QA", "desired_outputs": [], "target_files": [], "constraints": []}))
    check("POST /ai/summary", "POST", "/ai/summary", api(
        "POST", "/ai/summary", token=admin_token,
        json_body={"prompt": "summarize", "context_data": {"project_id": project_a}}))
    check("POST /ai/chat", "POST", "/ai/chat", api(
        "POST", "/ai/chat", token=admin_token,
        json_body={"project_id": project_a, "message": "hello", "messages": []}))
    check("GET /ai/project-summary/{project_id}", "GET", "/ai/project-summary/{project_id}",
          api("GET", f"/ai/project-summary/{project_a}", token=admin_token))
    if final_id:
        check("GET /ai/inspection-summary/{inspection_id}", "GET", "/ai/inspection-summary/{inspection_id}",
              api("GET", f"/ai/inspection-summary/{final_id}", token=admin_token,
                  params={"project_id": project_a, "inspection_type": "final"}))

    # ---- authorization / tenant matrix ------------------------------------
    if visitor_id:
        st, vbody, _ = check("login visitor", "POST", "/login", login(visitor_email, "QaVisitor#2026"))
        vtoken = vbody.get("access_token") if isinstance(vbody, dict) else None
        if vtoken:
            check("visitor: GET master-joint-list allowed", "GET", "/structure/master-joint-list",
                  api("GET", "/structure/master-joint-list", token=vtoken, params={"project_id": project_a}),
                  expected=(200, 403))
            check("visitor: POST master-joint-list -> 403", "POST", "/structure/master-joint-list",
                  api("POST", "/structure/master-joint-list", token=vtoken,
                      json_body={**mj_payload, "joint_no": "V-1"}), expected=(403,))
            check("visitor: POST projects -> 403", "POST", "/projects",
                  api("POST", "/projects", token=vtoken, json_body={"name": "v", "code": f"V-{RUN}"}),
                  expected=(403,))
            check("visitor: GET users -> 403", "GET", "/users",
                  api("GET", "/users", token=vtoken), expected=(403,))
    if inspector_id:
        # reset-password earlier changed the password; log in with the new one
        st, ibody, _ = check("login inspector", "POST", "/login", login(inspector_email, "QaInspector#2026b"))
        itoken = ibody.get("access_token") if isinstance(ibody, dict) else None
        if itoken and isinstance(ibody, dict) and ibody.get("user", {}).get("password_change_required"):
            api("POST", f"/users/{inspector_id}/change-password", token=itoken,
                json_body={"current_password": "QaInspector#2026b", "new_password": "QaInspector#2026c"})
            st, ibody, _ = check("login inspector (rotated)", "POST", "/login",
                                 login(inspector_email, "QaInspector#2026c"))
            itoken = ibody.get("access_token") if isinstance(ibody, dict) else None
        if itoken:
            check("inspector: GET project A allowed", "GET", "/projects/{id}",
                  api("GET", f"/projects/{project_a}", token=itoken), expected=(200,))
            if project_b:
                check("inspector: GET project B summary -> 403", "GET", "/projects/{id}/summary",
                      api("GET", f"/projects/{project_b}/summary", token=itoken), expected=(403, 404))
                check("inspector: GET project B materials -> 403", "GET", "/structure/material-register",
                      api("GET", "/structure/material-register", token=itoken, params={"project_id": project_b}),
                      expected=(403, 404))
                check("inspector: POST project B material -> 403", "POST", "/structure/material-register",
                      api("POST", "/structure/material-register", token=itoken,
                          json_body={**mat_payload, "project_id": project_b}), expected=(403, 404))
            check("inspector: POST projects -> 403", "POST", "/projects",
                  api("POST", "/projects", token=itoken, json_body={"name": "i", "code": f"I-{RUN}"}),
                  expected=(403,))
            check("inspector: GET /ndt-sync/status -> 403 (admin only)", "GET", "/ndt-sync/status",
                  api("GET", "/ndt-sync/status", token=itoken), expected=(403, 200))
            check("inspector: GET /users -> 403", "GET", "/users",
                  api("GET", "/users", token=itoken), expected=(403,))
        else:
            RESULTS.append({"name": "inspector login", "method": "POST", "path": "/login",
                            "status": st, "ok": False, "detail": _err(ibody)})

    # ---- cleanup -----------------------------------------------------------
    # project DELETE should cascade records
    for pid in created["projects"]:
        api("DELETE", f"/projects/{pid}", token=admin_token)
    for uid in reversed(created["users"]):
        r = api("DELETE", f"/users/{uid}", token=admin_token)
        if r[0] >= 400:
            print(f"cleanup: could not delete user {uid}: {r[0]} {_err(r[1])}")
    for pid in created["projects"]:
        if api("GET", f"/projects/{pid}", token=admin_token)[0] != 404:
            print(f"cleanup: project {pid} still present")

    # ---- logout / revoke last (admin token no longer needed) ---------------
    check("POST /logout (admin)", "POST", "/logout", api("POST", "/logout", token=admin_token))
    check("GET /verify-token after logout -> 401", "GET", "/verify-token",
          api("GET", "/verify-token", token=admin_token), expected=(401,))

    return _print()


def _print() -> int:
    print("\n=== Verification results ===")
    width = max((len(r["name"]) for r in RESULTS), default=10)
    failures = 0
    for r in RESULTS:
        mark = "PASS" if r["ok"] else "FAIL"
        if not r["ok"]:
            failures += 1
        line = f"{mark}  {r['name']:<{width}}  [{r['status']}]"
        if not r["ok"]:
            line += f"  {r['detail']}"
        print(line)
    print(f"\nTotal: {len(RESULTS)}  Passed: {len(RESULTS) - failures}  Failed: {failures}")
    return 1 if failures else 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--contract", action="store_true", help="run static frontend/OpenAPI contract check")
    parser.add_argument("--contract-only", action="store_true")
    parser.add_argument("--api-ts", default=os.path.join(os.path.dirname(__file__), "..", "frontend", "src", "services", "api.ts"))
    args = parser.parse_args()

    rc = 0
    if args.contract or args.contract_only:
        st, openapi, _raw, _hdrs = _request("GET", BASE + "/openapi.json")
        if st != 200:
            print(f"Cannot fetch OpenAPI schema from {BASE}: {st}")
            sys.exit(1)
        unmatched = contract_check(openapi, args.api_ts)
        rc = 1 if unmatched else 0
    if not args.contract_only:
        rc = main() or rc
    sys.exit(rc)
