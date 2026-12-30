"""Concurrent API load smoke against a running (PostgreSQL) test stack.

Runs a deterministic mixed read workload with worker threads, enforces per-endpoint
p95 latency budgets and zero errors, and writes a JSON report under artifacts/qa/.
Rate limits on the server must be raised for larger runs (CI does this).

Example (after seeding a local/test PostgreSQL stack):
    python scripts/load_test.py --base-url http://127.0.0.1:8000 \
        --workers 4 --requests 100

Budgets here are concurrent-load smoke budgets (looser than the single-request
perf_smoke gate) and the gate requires zero request errors.
"""
from __future__ import annotations

import argparse
import json
import math
import os
import statistics
import sys
import threading
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Tuple

import httpx

BACKEND_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = BACKEND_ROOT.parent
DEFAULT_OUT = REPO_ROOT / "artifacts" / "qa" / "load-test-report.json"

# Concurrent-load budgets are intentionally looser than the single-request
# perf_smoke p95 budgets to absorb scheduler/runner variance while still
# catching pathological regressions or errors.
BUDGETS_P95_MS = {
    "health_live": 500.0,
    "projects": 1000.0,
    "master_joint_list": 1000.0,
    "material_register": 1000.0,
    "data_quality": 2000.0,
    "assistant_chat": 3000.0,
}

# name, weight, method, path, kind of parameters
TASK_MIX = [
    ("health_live", 0.10, "GET", "/health/live", "none"),
    ("projects", 0.10, "GET", "/api/v1/projects", "auth"),
    ("master_joint_list", 0.30, "GET", "/api/v1/structure/master-joint-list", "list"),
    ("material_register", 0.30, "GET", "/api/v1/structure/material-register", "list"),
    ("data_quality", 0.10, "GET", "/api/v1/ai/data-quality/{project_id}", "auth"),
    ("assistant_chat", 0.10, "POST", "/api/v1/ai/assistant/chat", "assistant"),
]


def _percentile(values: List[float], pct: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    rank = max(0, min(len(ordered) - 1, math.ceil((pct / 100.0) * len(ordered)) - 1))
    return ordered[rank]


def _build_schedule(total: int) -> List[str]:
    counts = {
        name: max(1, int(round(total * weight)))
        for name, weight, _method, _path, _kind in TASK_MIX
    }
    current = sum(counts.values())
    order = [item[0] for item in TASK_MIX]
    i = 0
    while current > total:
        name = order[i % len(order)]
        if counts[name] > 1:
            counts[name] -= 1
            current -= 1
        i += 1
    while current < total:
        name = order[current % len(order)]
        counts[name] += 1
        current += 1
    schedule: List[str] = []
    remaining = dict(counts)
    while any(value > 0 for value in remaining.values()):
        for name in order:
            if remaining.get(name, 0) > 0:
                schedule.append(name)
                remaining[name] -= 1
    return schedule


def main() -> int:
    parser = argparse.ArgumentParser(description="Concurrent API load smoke")
    parser.add_argument("--base-url", default="http://127.0.0.1:8000")
    parser.add_argument("--email", default="e2e@example.test")
    parser.add_argument("--password", default="E2E-Pass-2026!")
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--requests", type=int, default=100)
    parser.add_argument("--timeout", type=float, default=30.0)
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT)
    args = parser.parse_args()
    if args.workers < 1 or args.requests < 1:
        parser.error("--workers and --requests must be positive")

    base_url = args.base_url.rstrip("/")
    meta = {item[0]: item for item in TASK_MIX}
    schedule = _build_schedule(args.requests)

    with httpx.Client(base_url=base_url, timeout=args.timeout) as setup_client:
        login = setup_client.post(
            "/api/v1/login", json={"username": args.email, "password": args.password}
        )
        if login.status_code != 200:
            print(f"Login failed ({login.status_code}): {login.text[:200]}", file=sys.stderr)
            return 2
        token = login.json()["access_token"]
        auth_headers = {"Authorization": f"Bearer {token}"}
        projects = setup_client.get("/api/v1/projects", headers=auth_headers)
        if projects.status_code != 200 or not projects.json():
            print("No accessible projects; seed the stack first.", file=sys.stderr)
            return 2
        project_id = projects.json()[0]["id"]

        def make_request(client: httpx.Client, name: str, index: int) -> Tuple[float, int]:
            _name, _weight, method, path, kind = meta[name]
            url = path.format(project_id=project_id)
            kwargs: Dict[str, Any] = {"headers": auth_headers}
            if kind == "list":
                kwargs["params"] = {"project_id": project_id, "limit": 50, "skip": (index % 4) * 50}
            elif kind == "assistant":
                kwargs["headers"] = {**auth_headers, "X-Request-ID": f"load-{index}"}
                kwargs["json"] = {
                    "project_id": project_id,
                    "message": "Check welder and WPS numbers for typos",
                }
            started = time.perf_counter()
            response = client.request(method, url, **kwargs)
            elapsed_ms = (time.perf_counter() - started) * 1000.0
            response.raise_for_status()
            return elapsed_ms, response.status_code

        # Warm up each endpoint once so connection/cache cold-start is excluded.
        with httpx.Client(base_url=base_url, timeout=args.timeout) as warmup:
            for idx, name in enumerate(meta):
                make_request(warmup, name, idx)

    thread_state = threading.local()

    def worker(chunk: List[Tuple[int, str]]) -> List[Tuple[str, float, int, str | None]]:
        client = httpx.Client(base_url=base_url, timeout=args.timeout)
        rows: List[Tuple[str, float, int, str | None]] = []
        try:
            for index, name in chunk:
                try:
                    elapsed_ms, status_code = make_request(client, name, index)
                    rows.append((name, elapsed_ms, status_code, None))
                except Exception as exc:  # failed requests count against the gate
                    rows.append((name, 0.0, 0, f"{type(exc).__name__}: {exc}"))
        finally:
            client.close()
        return rows

    chunks: List[List[Tuple[int, str]]] = [[] for _ in range(args.workers)]
    for index, name in enumerate(schedule):
        chunks[index % args.workers].append((index, name))

    started = time.perf_counter()
    all_rows: List[Tuple[str, float, int, str | None]] = []
    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        for rows in pool.map(worker, chunks):
            all_rows.extend(rows)
    elapsed_seconds = max(0.001, time.perf_counter() - started)

    by_endpoint: Dict[str, List[float]] = {name: [] for name in meta}
    errors: List[str] = []
    per_endpoint_errors: Counter = Counter()
    status_counts: Counter = Counter()
    for name, elapsed_ms, status_code, error in all_rows:
        if error:
            errors.append(f"{name}: {error}")
            per_endpoint_errors[name] += 1
            continue
        status_counts[status_code] += 1
        by_endpoint[name].append(elapsed_ms)

    results: Dict[str, Any] = {}
    failures: List[str] = []
    for name, _weight, method, path, _kind in TASK_MIX:
        samples = by_endpoint[name]
        budget = BUDGETS_P95_MS[name]
        p95 = round(_percentile(samples, 95), 3)
        passed = bool(samples) and p95 <= budget and per_endpoint_errors[name] == 0
        if p95 > budget:
            failures.append(f"{name}: p95 {p95} ms > budget {budget} ms")
        if per_endpoint_errors[name]:
            failures.append(f"{name}: {per_endpoint_errors[name]} request error(s)")
        results[name] = {
            "method": method,
            "path": path,
            "requests": len(samples) + per_endpoint_errors[name],
            "successes": len(samples),
            "errors": per_endpoint_errors[name],
            "p50_ms": round(statistics.median(samples), 3) if samples else None,
            "p95_ms": p95,
            "p99_ms": round(_percentile(samples, 99), 3) if samples else None,
            "max_ms": round(max(samples), 3) if samples else None,
            "budget_p95_ms": budget,
            "passed": passed,
        }
    if errors:
        failures.append(f"{len(errors)} total request error(s)")

    total_success = sum(len(samples) for samples in by_endpoint.values())
    report = {
        "generatedAt": datetime.now(timezone.utc).isoformat(),
        "baseUrl": base_url,
        "workers": args.workers,
        "requestedRequests": args.requests,
        "completedSuccesses": total_success,
        "durationSeconds": round(elapsed_seconds, 3),
        "throughputRps": round(total_success / elapsed_seconds, 2),
        "statusCounts": dict(status_counts),
        "budgetsP95Ms": BUDGETS_P95_MS,
        "results": results,
        "sampleErrors": errors[:10],
        "passed": not failures,
        "failures": failures,
    }
    out_path = args.out.expanduser().resolve()
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")

    print(f"Load smoke: {'PASS' if report['passed'] else 'FAIL'} "
          f"({base_url}, {args.workers} workers, {args.requests} requests, "
          f"{report['throughputRps']} req/s)")
    for name, row in results.items():
        print(
            f"  {name}: n={row['requests']} errors={row['errors']} "
            f"p50={row['p50_ms']} ms p95={row['p95_ms']} ms p99={row['p99_ms']} ms "
            f"budget={row['budget_p95_ms']} ms"
        )
    print(f"Report: {out_path}")
    for failure in failures:
        print(f"LOAD FAIL: {failure}", file=sys.stderr)
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
