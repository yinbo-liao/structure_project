"""PERF-004 summary aggregation query count, correctness and cache tests."""
import pytest
from sqlalchemy import event

from app.models import (
    NDTTest,
    StructureFinalInspection,
    StructureFitUpInspection,
    StructureMasterJointList,
    StructureMaterialRegister,
    StructureNDTRequest,
    StructureNDTStatusRecord,
    WelderRegister,
    WPSRegister,
)
from app.services import project_summary_service
from app.database import SessionLocal, engine


@pytest.fixture(autouse=True)
def _clear_summary_cache():
    project_summary_service.invalidate_summary_cache()
    yield
    project_summary_service.invalidate_summary_cache()


class StatementCounter:
    def __init__(self):
        self.count = 0

    def __call__(self, conn, cursor, statement, parameters, context, executemany):
        self.count += 1


def _count_statements(fn):
    counter = StatementCounter()
    event.listen(engine, "before_cursor_execute", counter)
    try:
        result = fn()
    finally:
        event.remove(engine, "before_cursor_execute", counter)
    return result, counter.count


def _seed_full_project(db, project_id):
    db.add_all([
        StructureMasterJointList(project_id=project_id, joint_no="J-1", draw_no="D-1", structure_category="COL", page_no="1", drawing_rev="A"),
        StructureMasterJointList(project_id=project_id, joint_no="J-2", draw_no="D-1", structure_category="COL", page_no="1", drawing_rev="A"),
        StructureMasterJointList(project_id=project_id, joint_no="J-3", draw_no="D-1", structure_category="COL", page_no="1", drawing_rev="A"),
        StructureMaterialRegister(project_id=project_id, piece_mark_no="PM-1", inspection_status="pending"),
        StructureMaterialRegister(project_id=project_id, piece_mark_no="PM-2", inspection_status="inspected"),
        StructureMaterialRegister(project_id=project_id, piece_mark_no="PM-3", inspection_status="rejected"),
        WPSRegister(project_id=project_id, wps_no="WPS-1", status="active"),
        WPSRegister(project_id=project_id, wps_no="WPS-2", status="inactive"),
        WelderRegister(project_id=project_id, welder_no="W-1", status="active"),
        WelderRegister(project_id=project_id, welder_no="W-2", status="inactive"),
    ])
    fitup1 = StructureFitUpInspection(
        project_id=project_id, joint_no="J-1", draw_no="D-1", structure_category="COL",
        page_no="1", drawing_rev="A", fit_up_result="Accepted",
        part1_piece_mark_no="PM-1", part2_piece_mark_no="PM-2",
    )
    fitup2 = StructureFitUpInspection(
        project_id=project_id, joint_no="J-2", draw_no="D-1", structure_category="COL",
        page_no="1", drawing_rev="A", fit_up_result="Rejected",
        part1_piece_mark_no="PM-2", part2_piece_mark_no="PM-4",
    )
    db.add_all([fitup1, fitup2])
    db.flush()
    final1 = StructureFinalInspection(
        project_id=project_id, joint_no="J-1", welder_no="W-1",
        final_result="accepted", weld_length=1000,
    )
    final2 = StructureFinalInspection(
        project_id=project_id, joint_no="J-2", welder_no="W-2",
        final_result="accepted", weld_length=500,
    )
    final3 = StructureFinalInspection(
        project_id=project_id, joint_no="J-3", welder_no="W-1",
        final_result="rejected", weld_length=900,
    )
    db.add_all([final1, final2, final3])
    db.flush()
    db.add_all([
        StructureNDTStatusRecord(
            project_id=project_id, final_id=final1.id, ndt_type="RT",
            ndt_result="accepted", rejected_length=0, weld_length=1000,
        ),
        StructureNDTStatusRecord(
            project_id=project_id, final_id=final2.id, ndt_type="RT",
            ndt_result="rejected", rejected_length=200, weld_length=500,
        ),
        # No NDTTest rows for UT: exercises the NDTStatusRecord fallback.
        StructureNDTStatusRecord(
            project_id=project_id, final_id=final1.id, ndt_type="UT",
            ndt_result="accepted", rejected_length=0, weld_length=800,
        ),
        NDTTest(
            project_id=project_id, project_type="structure", final_id=final1.id,
            method="RT", result="accepted", test_length=1000,
        ),
        NDTTest(
            project_id=project_id, project_type="structure", final_id=final2.id,
            method="RT", result="rejected", test_length=500,
        ),
        NDTTest(
            project_id=project_id, project_type="structure", final_id=final1.id,
            method="PMI", result="accepted", test_length=0,
        ),
        StructureNDTRequest(project_id=project_id, joint_no="J-1", ndt_type="RT", status="pending"),
        StructureNDTRequest(project_id=project_id, joint_no="J-2", ndt_type="RT", status="approved"),
    ])
    db.commit()


def test_summary_uses_at_most_four_statements_and_preserves_numbers(
    make_project, db_session, monkeypatch
):
    monkeypatch.setenv("SUMMARY_CACHE_TTL_SECONDS", "0")
    project = make_project()
    _seed_full_project(db_session, project["id"])

    summary, statement_count = _count_statements(
        lambda: project_summary_service.build_project_summary(db_session, project["id"])
    )
    assert statement_count <= 4, f"summary used {statement_count} SQL statements"

    assert summary.total_joints == 3
    assert summary.fitup_done == 2
    assert summary.final_done == 3
    assert summary.material_used == 3  # distinct PM-1/PM-2/PM-4 across fitup parts
    assert summary.material_pending_inspection == 1
    assert summary.material_inspected == 1
    assert summary.material_rejected == 1
    assert summary.ndt_requests_total == 2
    assert summary.ndt_requests_pending == 1
    assert summary.ndt_requests_approved == 1
    assert summary.ndt_done == 1
    assert summary.ndt_outstanding == 1
    assert summary.wps_total == 2
    assert summary.wps_active == 1
    assert summary.welder_total == 2
    assert summary.welder_active == 1

    rt = summary.ndt_weld_lengths_by_method["RT"]
    assert rt["tested_mm"] == 1500
    assert rt["rejected_mm"] == 200
    assert rt["accepted_mm"] == 1300
    assert summary.ndt_success_rates["RT"] == 86.67
    assert summary.ndt_joint_counts_by_method["RT"] == {
        "accepted_joints": 1, "rejected_joints": 1,
    }

    # Fallback to NDTStatusRecord when no NDTTest rows exist for the method.
    ut = summary.ndt_weld_lengths_by_method["UT"]
    assert ut == {"accepted_mm": 800.0, "rejected_mm": 0.0, "tested_mm": 800.0}
    assert summary.ndt_success_rates["UT"] == 100.0

    pmi = summary.ndt_joint_counts_by_method["PMI"]
    assert pmi == {"accepted_joints": 1, "rejected_joints": 0}
    assert summary.ndt_weld_lengths_by_method["PMI"] == {
        "accepted_mm": 1, "rejected_mm": 0, "tested_mm": 1,
    }

    welders = {row["welder_no"]: row for row in summary.welder_performance_top10}
    assert welders["W-1"]["total_mm"] == 1000
    assert welders["W-2"]["total_mm"] == 500
    assert welders["W-2"]["rejected_mm"] == 200
    assert welders["W-2"]["reject_rate"] == 40.0


def test_summary_cache_hit_and_write_invalidation(
    client, admin_headers, make_project, monkeypatch
):
    monkeypatch.setenv("SUMMARY_CACHE_TTL_SECONDS", "60")
    project_a = make_project("Summary A")
    project_b = make_project("Summary B")

    session = SessionLocal()
    try:
        first, first_count = _count_statements(
            lambda: project_summary_service.build_project_summary(session, project_a["id"])
        )
        assert first_count <= 4
        assert first.total_joints == 0

        _, second_count = _count_statements(
            lambda: project_summary_service.build_project_summary(session, project_a["id"])
        )
        assert second_count == 0, "second summary call should be served from cache"

        # Project B is cached independently.
        summary_b = project_summary_service.build_project_summary(session, project_b["id"])
        assert summary_b.project_id == project_b["id"]
        assert summary_b.total_joints == 0
    finally:
        session.close()

    # API write invalidates cached summaries; next read reflects the new row.
    created = client.post(
        "/api/v1/structure/material-register",
        headers=admin_headers,
        json={
            "project_id": project_a["id"],
            "piece_mark_no": "PM-CACHE",
            "material_type": "Plate",
            "grade": "A36",
            "thickness": "10",
        },
    )
    assert created.status_code == 200, created.text

    refreshed = client.get(
        f"/api/v1/projects/{project_a['id']}/summary", headers=admin_headers
    )
    assert refreshed.status_code == 200, refreshed.text
    assert refreshed.json()["material_pending_inspection"] == 1
    # Project B remains isolated and unchanged.
    refreshed_b = client.get(
        f"/api/v1/projects/{project_b['id']}/summary", headers=admin_headers
    )
    assert refreshed_b.json()["material_pending_inspection"] == 0


def test_empty_project_summary_defaults(client, admin_headers, make_project, monkeypatch):
    monkeypatch.setenv("SUMMARY_CACHE_TTL_SECONDS", "0")
    project = make_project()
    response = client.get(
        f"/api/v1/projects/{project['id']}/summary", headers=admin_headers
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["total_joints"] == 0
    assert body["fitup_done"] == 0
    assert body["final_done"] == 0
    assert body["material_used"] == 0
    assert body["ndt_success_rates"]["RT"] == 0.0
    assert body["ndt_joint_counts_by_method"]["RT"] == {
        "accepted_joints": 0, "rejected_joints": 0,
    }
    assert body["welder_performance_top10"] == []
