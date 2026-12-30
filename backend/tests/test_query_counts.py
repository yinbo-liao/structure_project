"""PERF-005 SQL statement-count (N+1) regression tests."""
import pytest
from sqlalchemy import event

from app.database import engine
from app.models import (
    StructureFinalInspection,
    StructureFitUpInspection,
    StructureMasterJointList,
    StructureMaterialRegister,
    StructureNDTRequest,
)


class _Counter:
    def __init__(self):
        self.count = 0

    def __call__(self, conn, cursor, statement, parameters, context, executemany):
        self.count += 1


def _count(fn):
    counter = _Counter()
    event.listen(engine, "before_cursor_execute", counter)
    try:
        result = fn()
    finally:
        event.remove(engine, "before_cursor_execute", counter)
    return result, counter.count


def _master_row(project_id, index):
    return StructureMasterJointList(
        project_id=project_id, joint_no=f"J-{index}", draw_no=f"D-{index}",
        structure_category="COL", page_no="1", drawing_rev="A",
    )


def _material_row(project_id, index):
    return StructureMaterialRegister(
        project_id=project_id, piece_mark_no=f"PM-{index}",
        material_type="Plate", grade="A36", thickness="10",
    )


def _fitup_rows(project_id, count):
    rows = []
    for index in range(count):
        rows.append(StructureFitUpInspection(
            project_id=project_id, joint_no=f"J-{index}", draw_no=f"D-{index}",
            structure_category="COL", page_no="1", drawing_rev="A",
            fit_up_result="Accepted",
        ))
    return rows


def _final_rows(project_id, fitup_ids):
    rows = []
    for index, fitup_id in enumerate(fitup_ids):
        rows.append(StructureFinalInspection(
            project_id=project_id, fitup_id=fitup_id, joint_no=f"J-{index}",
            final_result="accepted",
        ))
    return rows


def _ndt_request_row(project_id, index, final_id):
    return StructureNDTRequest(
        project_id=project_id, joint_no=f"J-{index}", ndt_type="RT",
        status="pending", final_id=final_id,
    )


@pytest.mark.parametrize("endpoint,seeder", [
    ("/api/v1/structure/master-joint-list", lambda p, n: [_master_row(p, i) for i in range(n)]),
    ("/api/v1/structure/material-register", lambda p, n: [_material_row(p, i) for i in range(n)]),
    ("/api/v1/structure/fitup-inspection", lambda p, n: _fitup_rows(p, n)),
])
def test_list_endpoint_query_count_constant_with_row_count(
    client, admin_headers, make_project, db_session, endpoint, seeder
):
    project_one = make_project()
    project_many = make_project()
    db_session.add_all(seeder(project_one["id"], 1))
    db_session.add_all(seeder(project_many["id"], 5))
    db_session.commit()

    one, count_one = _count(lambda: client.get(
        endpoint, headers=admin_headers,
        params={"project_id": project_one["id"], "limit": 100},
    ))
    many, count_many = _count(lambda: client.get(
        endpoint, headers=admin_headers,
        params={"project_id": project_many["id"], "limit": 100},
    ))
    assert one.status_code == 200, one.text
    assert many.status_code == 200, many.text
    assert len(one.json()) == 1
    assert len(many.json()) == 5
    assert count_one == count_many, (
        f"{endpoint} N+1 detected: 1 row={count_one} statements, 5 rows={count_many}"
    )
    assert count_many <= 10


def test_ndt_requests_query_count_constant_with_row_count(
    client, admin_headers, make_project, db_session
):
    projects = []
    for count in (1, 5):
        project = make_project()
        final = StructureFinalInspection(
            project_id=project["id"], joint_no="J-FINAL", final_result="accepted",
        )
        db_session.add(final)
        db_session.flush()
        db_session.add_all([
            _ndt_request_row(project["id"], i, final.id) for i in range(count)
        ])
        db_session.commit()
        projects.append((project["id"], count))

    (one_id, _), (many_id, _) = projects
    one, count_one = _count(lambda: client.get(
        "/api/v1/structure/ndt-requests", headers=admin_headers,
        params={"project_id": one_id, "limit": 100},
    ))
    many, count_many = _count(lambda: client.get(
        "/api/v1/structure/ndt-requests", headers=admin_headers,
        params={"project_id": many_id, "limit": 100},
    ))
    assert one.status_code == 200, one.text
    assert many.status_code == 200, many.text
    assert len(one.json()) == 1
    assert len(many.json()) == 5
    assert count_one == count_many
    assert count_many <= 10


def test_final_inspection_eager_loads_fitup_without_n_plus_one(
    client, admin_headers, make_project, db_session
):
    project_one = make_project()
    project_many = make_project()
    fitup_one = _fitup_rows(project_one["id"], 1)
    fitup_many = _fitup_rows(project_many["id"], 5)
    db_session.add_all(fitup_one + fitup_many)
    db_session.flush()
    db_session.add_all(_final_rows(project_one["id"], [f.id for f in fitup_one]))
    db_session.add_all(_final_rows(project_many["id"], [f.id for f in fitup_many]))
    db_session.commit()

    one, count_one = _count(lambda: client.get(
        "/api/v1/structure/final-inspection", headers=admin_headers,
        params={"project_id": project_one["id"], "limit": 100},
    ))
    many, count_many = _count(lambda: client.get(
        "/api/v1/structure/final-inspection", headers=admin_headers,
        params={"project_id": project_many["id"], "limit": 100},
    ))
    assert one.status_code == 200, one.text
    assert many.status_code == 200, many.text
    assert len(one.json()) == 1
    assert len(many.json()) == 5  # no duplicate rows from joinedload
    assert count_one == count_many, (
        f"final-inspection N+1 detected: 1 row={count_one}, 5 rows={count_many}"
    )
    # Fit-up metadata is present from the eager load.
    assert all(row.get("draw_no") for row in many.json())


def test_project_detail_and_dashboard_query_count_constant(
    client, admin_headers, make_project, db_session, monkeypatch
):
    monkeypatch.setenv("SUMMARY_CACHE_TTL_SECONDS", "0")
    project_one = make_project()
    project_many = make_project()
    db_session.add_all([_master_row(project_one["id"], 0)])
    db_session.add_all([_master_row(project_many["id"], i) for i in range(5)])
    db_session.add_all([_material_row(project_one["id"], 0)])
    db_session.add_all([_material_row(project_many["id"], i) for i in range(5)])
    db_session.commit()

    detail_one, detail_count_one = _count(lambda: client.get(
        f"/api/v1/projects/{project_one['id']}", headers=admin_headers,
    ))
    detail_many, detail_count_many = _count(lambda: client.get(
        f"/api/v1/projects/{project_many['id']}", headers=admin_headers,
    ))
    assert detail_one.status_code == 200
    assert detail_many.status_code == 200
    assert detail_count_one == detail_count_many
    assert detail_count_many <= 8

    summary_one, summary_count_one = _count(lambda: client.get(
        f"/api/v1/projects/{project_one['id']}/summary", headers=admin_headers,
    ))
    summary_many, summary_count_many = _count(lambda: client.get(
        f"/api/v1/projects/{project_many['id']}/summary", headers=admin_headers,
    ))
    assert summary_one.status_code == 200, summary_one.text
    assert summary_many.status_code == 200, summary_many.text
    assert summary_count_one == summary_count_many
    assert summary_many.json()["total_joints"] == 5
    # Route auth/project-access overhead + at most 4 summary statements.
    assert summary_count_many <= 12
