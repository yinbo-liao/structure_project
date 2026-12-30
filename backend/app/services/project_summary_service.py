"""Project summary aggregation shared by the dashboard route and AI tools.

PERF-004: the previous implementation issued one query per count/per method
(~25 SQL statements). This version performs:
  1. project lookup;
  2. one aggregate SELECT with scalar subqueries for all simple counts;
  3. one query for the project's NDT test rows (joined to final welder);
  4. one query for the project's NDT status rows (joined to final result);
and computes the per-method/welder statistics in Python. Results are cached
per project for ``SUMMARY_CACHE_TTL_SECONDS`` (default 15s, 0 disables), with
write invalidation handled by the request middleware.
"""
from __future__ import annotations

import json
import os
from typing import Optional

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.cache import cache_delete_pattern, cache_get, cache_set


def _method_code(value):
    """Normalize an ``NDTTypes`` enum (or plain string) to its stored code."""
    return getattr(value, 'value', value)


def _recorded_rejected_lengths(db: Session, project_id: int) -> dict:
    """Map ``(final_id, method)`` to the rejected length recorded on the NDT status row.

    Kept as a public helper for compatibility; the summary now derives the same
    map from the single status-row query.
    """
    rows = db.query(
        StructureNDTStatusRecord.final_id,
        StructureNDTStatusRecord.ndt_type,
        StructureNDTStatusRecord.rejected_length,
    ).filter(
        StructureNDTStatusRecord.project_id == project_id,
        func.lower(StructureNDTStatusRecord.ndt_result) == 'rejected',
    ).all()
    recorded = {}
    for final_id, ndt_type, rejected_length in rows:
        key = (final_id, _method_code(ndt_type))
        length = float(rejected_length or 0.0)
        if key not in recorded or length > recorded[key]:
            recorded[key] = length
    return recorded


def _recorded_from_rows(status_rows) -> dict:
    recorded = {}
    for row in status_rows:
        if str(row.ndt_result or '').lower() != 'rejected':
            continue
        key = (row.final_id, _method_code(row.ndt_type))
        length = float(row.rejected_length or 0.0)
        if key not in recorded or length > recorded[key]:
            recorded[key] = length
    return recorded


def _capped_rejected_length(recorded: float, test_length: float) -> float:
    """Rejected length for one test row, never negative or above the test length."""
    test_length = float(test_length or 0.0)
    if test_length <= 0.0:
        return 0.0
    return min(max(float(recorded or 0.0), 0.0), test_length)


from app.models import (
    Project as ProjectModel,
    StructureFitUpInspection,
    StructureFinalInspection,
    StructureMaterialRegister,
    StructureMasterJointList,
    StructureNDTRequest,
    StructureNDTStatusRecord,
    NDTTest,
    WPSRegister,
    WelderRegister,
)
from app.schemas import ProjectSummary


SUMMARY_CACHE_TTL_ENV = "SUMMARY_CACHE_TTL_SECONDS"
DEFAULT_SUMMARY_CACHE_TTL = 15.0


def summary_cache_ttl() -> float:
    raw = os.getenv(SUMMARY_CACHE_TTL_ENV, str(DEFAULT_SUMMARY_CACHE_TTL))
    try:
        value = float(str(raw).strip())
    except (TypeError, ValueError):
        return DEFAULT_SUMMARY_CACHE_TTL
    return max(0.0, value)


def invalidate_summary_cache() -> None:
    """Drop all cached project summaries (safe, cross-project isolated)."""
    try:
        cache_delete_pattern("summary:project:*")
    except Exception:
        pass


def _summary_cache_key(project_id: int) -> str:
    return f"summary:project:{project_id}"


def _scalar_count(db: Session, model, *filters):
    return db.query(func.count(model.id)).filter(*filters).scalar_subquery()


def _build_summary_uncached(db: Session, project_id: int) -> ProjectSummary:
    project_row = (
        db.query(ProjectModel.id, ProjectModel.name)
        .filter(ProjectModel.id == project_id)
        .first()
    )
    if project_row is None:
        raise LookupError(f"Project {project_id} not found")
    project_name = project_row[1]

    # One SELECT containing scalar subqueries for all simple counts.
    used_marks = db.query(
        StructureFitUpInspection.part1_piece_mark_no.label("piece_mark_no")
    ).filter(
        StructureFitUpInspection.project_id == project_id,
        StructureFitUpInspection.part1_piece_mark_no.isnot(None),
    ).union(
        db.query(
            StructureFitUpInspection.part2_piece_mark_no.label("piece_mark_no")
        ).filter(
            StructureFitUpInspection.project_id == project_id,
            StructureFitUpInspection.part2_piece_mark_no.isnot(None),
        )
    ).subquery()

    counts = db.query(
        _scalar_count(
            db, StructureMasterJointList,
            StructureMasterJointList.project_id == project_id,
        ).label("total_joints"),
        _scalar_count(
            db, StructureFitUpInspection,
            StructureFitUpInspection.project_id == project_id,
        ).label("fitup_done"),
        _scalar_count(
            db, StructureFinalInspection,
            StructureFinalInspection.project_id == project_id,
        ).label("final_done"),
        db.query(func.count(func.distinct(used_marks.c.piece_mark_no))).scalar_subquery().label("material_used"),
        _scalar_count(
            db, StructureMaterialRegister,
            StructureMaterialRegister.project_id == project_id,
            StructureMaterialRegister.inspection_status == "pending",
        ).label("material_pending"),
        _scalar_count(
            db, StructureMaterialRegister,
            StructureMaterialRegister.project_id == project_id,
            StructureMaterialRegister.inspection_status == "inspected",
        ).label("material_inspected"),
        _scalar_count(
            db, StructureMaterialRegister,
            StructureMaterialRegister.project_id == project_id,
            StructureMaterialRegister.inspection_status == "rejected",
        ).label("material_rejected"),
        _scalar_count(
            db, StructureNDTRequest,
            StructureNDTRequest.project_id == project_id,
        ).label("ndt_requests_total"),
        _scalar_count(
            db, StructureNDTRequest,
            StructureNDTRequest.project_id == project_id,
            StructureNDTRequest.status == "pending",
        ).label("ndt_requests_pending"),
        _scalar_count(
            db, StructureNDTRequest,
            StructureNDTRequest.project_id == project_id,
            StructureNDTRequest.status == "approved",
        ).label("ndt_requests_approved"),
        _scalar_count(
            db, StructureFinalInspection,
            StructureFinalInspection.project_id == project_id,
            StructureFinalInspection.final_result.ilike("accepted"),
        ).label("accepted_finals"),
        db.query(func.count(func.distinct(NDTTest.final_id)))
        .filter(
            NDTTest.project_id == project_id,
            NDTTest.result == "accepted",
        ).scalar_subquery().label("ndt_done"),
        _scalar_count(
            db, WPSRegister,
            WPSRegister.project_id == project_id,
        ).label("wps_total"),
        _scalar_count(
            db, WPSRegister,
            WPSRegister.project_id == project_id,
            WPSRegister.status == "active",
        ).label("wps_active"),
        _scalar_count(
            db, WelderRegister,
            WelderRegister.project_id == project_id,
        ).label("welder_total"),
        _scalar_count(
            db, WelderRegister,
            WelderRegister.project_id == project_id,
            WelderRegister.status == "active",
        ).label("welder_active"),
    ).one()

    ndt_rows = db.query(
        NDTTest.id,
        NDTTest.final_id,
        NDTTest.method,
        NDTTest.result,
        NDTTest.test_length,
        StructureFinalInspection.welder_no,
    ).outerjoin(
        StructureFinalInspection,
        StructureFinalInspection.id == NDTTest.final_id,
    ).filter(NDTTest.project_id == project_id).all()

    status_rows = db.query(
        StructureNDTStatusRecord.final_id,
        StructureNDTStatusRecord.ndt_type,
        StructureNDTStatusRecord.ndt_result,
        StructureNDTStatusRecord.rejected_length,
        StructureNDTStatusRecord.weld_length,
        StructureFinalInspection.final_result,
    ).outerjoin(
        StructureFinalInspection,
        StructureFinalInspection.id == StructureNDTStatusRecord.final_id,
    ).filter(StructureNDTStatusRecord.project_id == project_id).all()

    total_joints_count = int(counts.total_joints or 0)
    fitup_done_count = int(counts.fitup_done or 0)
    final_done_count = int(counts.final_done or 0)
    material_used_count = int(counts.material_used or 0)
    material_pending_count = int(counts.material_pending or 0)
    material_inspected_count = int(counts.material_inspected or 0)
    material_rejected_count = int(counts.material_rejected or 0)
    ndt_requests_total = int(counts.ndt_requests_total or 0)
    ndt_requests_pending = int(counts.ndt_requests_pending or 0)
    ndt_requests_approved = int(counts.ndt_requests_approved or 0)
    accepted_finals_count = int(counts.accepted_finals or 0)
    ndt_done_count = int(counts.ndt_done or 0)
    wps_total = int(counts.wps_total or 0)
    wps_active = int(counts.wps_active or 0)
    welder_total = int(counts.welder_total or 0)
    welder_active = int(counts.welder_active or 0)

    recorded_rejected = _recorded_from_rows(status_rows)
    rejected_tests = [row for row in ndt_rows if row.result == "rejected"]
    test_length_total = sum(float(row.test_length or 0.0) for row in ndt_rows)
    weld_reject_length = sum(
        _capped_rejected_length(
            recorded_rejected.get((row.final_id, _method_code(row.method)), 0.0),
            row.test_length,
        )
        for row in rejected_tests
    )

    if test_length_total <= 0.0:
        accepted_status = [
            row for row in status_rows
            if str(row.final_result or "").lower() == "accepted"
        ]
        test_length_total = sum(float(row.weld_length or 0.0) for row in accepted_status)
        weld_reject_length = sum(float(row.rejected_length or 0.0) for row in accepted_status)

    weld_accept_length = max((test_length_total - weld_reject_length), 0.0)

    length_based_methods = ["RT", "UT", "MPI", "PT"]
    joint_based_methods = ["PMI", "FT"]
    all_ndt_methods = length_based_methods + joint_based_methods

    ndt_success_rates = {}
    ndt_weld_lengths_by_method = {}
    ndt_joint_counts_by_method = {}

    for ndt_type in all_ndt_methods:
        method_rows = [
            row for row in ndt_rows if _method_code(row.method) == ndt_type
        ]
        if ndt_type in length_based_methods:
            valid_rows = [
                row for row in method_rows
                if row.result in ("accepted", "rejected", "pending")
            ]
            tested_len = sum(float(row.test_length or 0.0) for row in valid_rows)
            acc_joints = len({
                row.final_id for row in valid_rows
                if row.result == "accepted" and row.final_id is not None
            })
            rej_joints = len({
                row.final_id for row in valid_rows
                if row.result == "rejected" and row.final_id is not None
            })
            rejected_len = sum(
                _capped_rejected_length(
                    recorded_rejected.get((row.final_id, _method_code(row.method)), 0.0),
                    row.test_length,
                )
                for row in rejected_tests
                if _method_code(row.method) == ndt_type
            )
            if tested_len <= 0.0 and acc_joints == 0 and rej_joints == 0:
                fallback_rows = [
                    row for row in status_rows
                    if _method_code(row.ndt_type) == ndt_type
                    and str(row.final_result or "").lower() == "accepted"
                    and row.ndt_result in ("accepted", "rejected", "pending")
                ]
                tested_len = sum(float(row.weld_length or 0.0) for row in fallback_rows)
                rejected_len = sum(float(row.rejected_length or 0.0) for row in fallback_rows)
                acc_joints = len({
                    row.final_id for row in fallback_rows
                    if row.ndt_result == "accepted" and row.final_id is not None
                })
                rej_joints = len({
                    row.final_id for row in fallback_rows
                    if row.ndt_result == "rejected" and row.final_id is not None
                })

            accepted_len = max(tested_len - rejected_len, 0.0)
            total_len = accepted_len + rejected_len
            success_rate = (accepted_len / total_len * 100.0) if total_len > 0 else 0.0
            ndt_success_rates[ndt_type] = round(success_rate, 2)
            if tested_len > 0:
                ndt_weld_lengths_by_method[ndt_type] = {
                    "accepted_mm": round(accepted_len, 3),
                    "rejected_mm": round(rejected_len, 3),
                    "tested_mm": round(tested_len, 3),
                }
            ndt_joint_counts_by_method[ndt_type] = {
                "accepted_joints": acc_joints,
                "rejected_joints": rej_joints,
            }
        else:
            acc_joints = len({
                row.final_id for row in method_rows
                if row.result == "accepted" and row.final_id is not None
            })
            rej_joints = len({
                row.final_id for row in method_rows
                if row.result == "rejected" and row.final_id is not None
            })
            if acc_joints == 0 and rej_joints == 0:
                fallback_rows = [
                    row for row in status_rows
                    if _method_code(row.ndt_type) == ndt_type
                    and str(row.final_result or "").lower() == "accepted"
                ]
                acc_joints = len({
                    row.final_id for row in fallback_rows
                    if row.ndt_result == "accepted" and row.final_id is not None
                })
                rej_joints = len({
                    row.final_id for row in fallback_rows
                    if row.ndt_result == "rejected" and row.final_id is not None
                })
            total_joints = acc_joints + rej_joints
            success_rate = (acc_joints / total_joints * 100.0) if total_joints > 0 else 0.0
            ndt_success_rates[ndt_type] = round(success_rate, 2)
            ndt_joint_counts_by_method[ndt_type] = {
                "accepted_joints": acc_joints,
                "rejected_joints": rej_joints,
            }
            if total_joints > 0:
                ndt_weld_lengths_by_method[ndt_type] = {
                    "accepted_mm": acc_joints,
                    "rejected_mm": rej_joints,
                    "tested_mm": total_joints,
                }

    welder_stats = {}
    for row in ndt_rows:
        if row.welder_no is None or _method_code(row.method) not in ("RT", "UT"):
            continue
        stats = welder_stats.setdefault(row.welder_no, {"tested": 0.0, "rejected": 0.0})
        test_len = float(row.test_length or 0.0)
        stats["tested"] += test_len
        if row.result == "rejected":
            stats["rejected"] += _capped_rejected_length(
                recorded_rejected.get((row.final_id, _method_code(row.method)), 0.0),
                test_len,
            )

    welder_performance = []
    for welder_no, stats in welder_stats.items():
        test_len = stats["tested"]
        rejected_len_w = stats["rejected"]
        rate_w = (rejected_len_w / test_len * 100.0) if test_len > 0 else 0.0
        retrain = (test_len >= 100000.0) and (rate_w > 2.0)
        welder_performance.append({
            "welder_no": welder_no,
            "total_mm": round(test_len, 3),
            "rejected_mm": round(rejected_len_w, 3),
            "reject_rate": round(rate_w, 2),
            "retrain": retrain,
        })
    welder_performance.sort(key=lambda x: x["reject_rate"], reverse=True)
    welder_performance_top10 = welder_performance[:10]

    material_missing_from_fitup = max(total_joints_count - fitup_done_count, 0)
    fitup_outstanding = max(total_joints_count - fitup_done_count, 0)
    final_outstanding = max(fitup_done_count - final_done_count, 0)

    return ProjectSummary(
        project_id=project_id,
        project_name=project_name,
        total_joints=total_joints_count,
        fitup_done=fitup_done_count,
        final_done=final_done_count,
        material_used=material_used_count,
        material_missing_from_fitup=material_missing_from_fitup,
        material_pending_inspection=material_pending_count,
        material_inspected=material_inspected_count,
        material_rejected=material_rejected_count,
        ndt_requests_total=ndt_requests_total,
        ndt_requests_pending=ndt_requests_pending,
        ndt_requests_approved=ndt_requests_approved,
        weld_accept_length_total=weld_accept_length,
        weld_reject_length_total=weld_reject_length,
        ndt_success_rates=ndt_success_rates,
        ndt_weld_lengths_by_method=ndt_weld_lengths_by_method,
        ndt_joint_counts_by_method=ndt_joint_counts_by_method,
        welder_performance_top10=welder_performance_top10,
        fitup_outstanding=fitup_outstanding,
        final_outstanding=final_outstanding,
        ndt_done=ndt_done_count,
        ndt_outstanding=max(accepted_finals_count - ndt_done_count, 0),
        wps_total=wps_total,
        wps_active=wps_active,
        welder_total=welder_total,
        welder_active=welder_active,
    )


def build_project_summary(db: Session, project_id: int) -> ProjectSummary:
    """Compute or return the cached dashboard summary for an existing project."""
    ttl = summary_cache_ttl()
    cache_key = _summary_cache_key(project_id)
    if ttl > 0:
        cached = cache_get(cache_key)
        if cached:
            try:
                return ProjectSummary(**json.loads(cached))
            except Exception:
                pass

    summary = _build_summary_uncached(db, project_id)
    if ttl > 0:
        try:
            cache_set(
                cache_key,
                json.dumps(summary.model_dump(), default=str),
                ttl=max(1, int(ttl)),
            )
        except Exception:
            pass
    return summary
