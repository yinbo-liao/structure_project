"""Repeatable API performance smoke gate against a running local/test stack.

Measures p50/p95/p99 latency (seconds -> ms) for representative read and
assistant endpoints, enforces configurable p95 budgets, and writes a JSON
report under artifacts/qa/. Uses the seeded E2E/perf account and SQLite stack;
the assistant endpoint is expected to run the deterministic no-LLM fallback.

Example (after starting the backend and seeding data):
    python scripts/perf_smoke.py --base-url http://127.0.0.1:8000 --iterations 10
"""
from __future__ import annotations

import argparse
import json
import math
import statistics
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Tuple

import httpx

BACKEND_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = BACKEND_ROOT.parent
DEFAULT_OUT = REPO_ROOT / "artifacts" / "qa" / "perf-report.json"

DEFAULT_BUDGETS_MS = {
    "health_live": 150.0,
    "projects": 500.0,
    "master_joint_list": 700.0,
    "material_register": 700.0,
    "data_quality": 1500.0,
    "assistant_chat": 2500.0,
}


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="API performance smoke/budget gate")
    parser.add_argument("--base-url", default="http://127.0.0.1:8000")
    parser.add_argument("--email", default="e2e@example.test")
    parser.add_argument("--password", default="E2E-Pass-2026!")
    parser.add_argument("--iterations", type=int, default=10)
    parser.add_argument("--timeout", type=float, default=30.0)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    return parser.parse_args()


def _percentile(values: List[float], pct: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    rank = max(0, min(len(ordered) - 1, math.ceil((pct / 100.0) * len(ordered)) - 1))
    return ordered[rank]


def _measure(client: httpx.Client, method: str, path: str, **kwargs) -> Tuple[float, int]:
    started = time.perf_counter()
    response = client.request(method, path, **kwargs)
    elapsed_ms = (time.perf_counter() - started) * 1000.0
    response.raise_for_status()
    return elapsed_ms, response.status_code


def main() -> int:
    args = _parse_args()
    base_url = args.base_url.rstrip("/")
    iterations = max(1, args.iterations)
    failures: List[str] = []

    with httpx.Client(base_url=base_url, timeout=args.timeout) as client:
        login = client.post(
            "/api/v1/login",
            json={"username": args.email, "password": args.password},
        )
        if login.status_code != 200:
            print(f"Login failed ({login.status_code}): {login.text[:200]}", file=sys.stderr)
            return 2
        token = login.json()["access_token"]
        headers = {"Authorization": f"Bearer {token}"}

        projects = client.get("/api/v1/projects", headers=headers)
        if projects.status_code != 200 or not projects.json():
            print(f"Projects unavailable ({projects.status_code}); seed E2E data first", file=sys.stderr)
            return 2
        project_id = projects.json()[0]["id"]

        endpoints = [
            ("health_live", "GET", "/health/live", {}),
            ("projects", "GET", "/api/v1/projects", {"headers": headers}),
            (
                "master_joint_list",
                "GET",
                "/api/v1/structure/master-joint-list",
                {"params": {"project_id": project_id, "limit": 100}, "headers": headers},
            ),
            (
                "material_register",
                "GET",
                "/api/v1/structure/material-register",
                {"params": {"project_id": project_id, "limit": 100}, "headers": headers},
            ),
            (
                "data_quality",
                "GET",
                f"/api/v1/ai/data-quality/{project_id}",
                {"headers": headers},
            ),
            (
                "assistant_chat",
                "POST",
                "/api/v1/ai/assistant/chat",
                {
                    "headers": {**headers, "X-Request-ID": "perf-smoke"},
                    "json": {
                        "project_id": project_id,
                        "message": "Check welder and WPS numbers for typos",
                    },
                },
            ),
        ]

        results: Dict[str, Dict[str, object]] = {}
        for name, method, path, kwargs in endpoints:
            try:
                _measure(client, method, path, **kwargs)  # warm-up, excluded
                samples = []
                statuses = set()
                for _ in range(iterations):
                    elapsed_ms, status_code = _measure(client, method, path, **kwargs)
                    samples.append(round(elapsed_ms, 3))
                    statuses.add(status_code)
                p50 = round(statistics.median(samples), 3)
                p95 = round(_percentile(samples, 95), 3)
                p99 = round(_percentile(samples, 99), 3)
                budget = DEFAULT_BUDGETS_MS[name]
                passed = p95 <= budget
                if not passed:
                    failures.append(f"{name}: p95 {p95} ms > budget {budget} ms")
                results[name] = {
                    "method": method,
                    "path": path,
                    "iterations": iterations,
                    "statuses": sorted(statuses),
                    "p50_ms": p50,
                    "p95_ms": p95,
                    "p99_ms": p99,
                    "max_ms": round(max(samples), 3),
                    "budget_p95_ms": budget,
                    "passed": passed,
                    "samples_ms": samples,
                }
            except Exception as exc:  # a failed endpoint fails the gate
                failures.append(f"{name}: {type(exc).__name__}: {exc}")
                results[name] = {"method": method, "path": path, "error": str(exc), "passed": False}

    report = {
        "generatedAt": datetime.now(timezone.utc).isoformat(),
        "baseUrl": base_url,
        "iterations": iterations,
        "budgetsP95Ms": DEFAULT_BUDGETS_MS,
        "results": results,
        "passed": not failures,
        "failures": failures,
    }
    out_path = Path(args.out).expanduser().resolve()
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")

    print(f"Performance smoke: {'PASS' if report['passed'] else 'FAIL'} ({base_url}, n={iterations})")
    for name, row in results.items():
        if "error" in row:
            print(f"  {name}: ERROR {row['error']}")
        else:
            print(
                f"  {name}: p50={row['p50_ms']} ms p95={row['p95_ms']} ms "
                f"p99={row['p99_ms']} ms budget={row['budget_p95_ms']} ms"
            )
    print(f"Report: {out_path}")
    for failure in failures:
        print(f"PERF FAIL: {failure}", file=sys.stderr)
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
