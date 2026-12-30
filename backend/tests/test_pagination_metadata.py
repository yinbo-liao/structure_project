"""PERF-002 additive pagination metadata and sorting contract."""
import pytest

from app.models import (
    StructureFitUpInspection,
    StructureFinalInspection,
    StructureMasterJointList,
    StructureMaterialRegister,
    StructureNDTRequest,
)


PAGINATED_ENDPOINTS = [
    "/api/v1/structure/master-joint-list",
    "/api/v1/structure/material-register",
    "/api/v1/structure/fitup-inspection",
    "/api/v1/structure/final-inspection",
    "/api/v1/structure/ndt-requests",
    "/api/v1/structure/ndt-tests",
    "/api/v1/wps-register",
    "/api/v1/welder-register",
]


def test_list_pagination_headers_and_total_respect_filters(
    client, admin_headers, make_project, db_session
):
    project = make_project()
    db_session.add_all([
        StructureMaterialRegister(project_id=project["id"], piece_mark_no="PM-2", material_type="Pipe"),
        StructureMaterialRegister(project_id=project["id"], piece_mark_no="PM-1", material_type="Plate"),
        StructureMaterialRegister(project_id=project["id"], piece_mark_no="PM-3", material_type="Plate"),
    ])
    db_session.commit()

    page = client.get(
        "/api/v1/structure/material-register",
        headers=admin_headers,
        params={"project_id": project["id"], "limit": 2, "skip": 0, "sort": "-id"},
    )
    assert page.status_code == 200, page.text
    assert page.headers["X-Total-Count"] == "3"
    assert page.headers["X-Page-Limit"] == "2"
    assert page.headers["X-Page-Skip"] == "0"
    assert page.headers["X-Page-Sort"] == "-id"
    assert [row["piece_mark_no"] for row in page.json()] == ["PM-3", "PM-1"]

    filtered = client.get(
        "/api/v1/structure/material-register",
        headers=admin_headers,
        params={
            "project_id": project["id"],
            "material_type": "plate",
            "limit": 1,
            "sort": "piece_mark_no",
        },
    )
    assert filtered.status_code == 200, filtered.text
    assert filtered.headers["X-Total-Count"] == "2"
    assert [row["piece_mark_no"] for row in filtered.json()] == ["PM-1"]

    # Multiple sort keys + stable id tiebreaker.
    multi = client.get(
        "/api/v1/structure/material-register",
        headers=admin_headers,
        params={
            "project_id": project["id"],
            "sort": "-material_type,piece_mark_no",
            "limit": 3,
        },
    )
    assert multi.status_code == 200
    assert [row["piece_mark_no"] for row in multi.json()] == ["PM-1", "PM-3", "PM-2"]


def test_master_joint_sort_and_invalid_sort_returns_400(client, admin_headers, make_project, db_session):
    project = make_project()
    db_session.add_all([
        StructureMasterJointList(project_id=project["id"], joint_no="J-200", draw_no="D-B", structure_category="COL", page_no="1", drawing_rev="A"),
        StructureMasterJointList(project_id=project["id"], joint_no="J-100", draw_no="D-A", structure_category="COL", page_no="1", drawing_rev="A"),
    ])
    db_session.commit()

    response = client.get(
        "/api/v1/structure/master-joint-list",
        headers=admin_headers,
        params={"project_id": project["id"], "sort": "joint_no"},
    )
    assert response.status_code == 200
    assert [row["joint_no"] for row in response.json()] == ["J-100", "J-200"]
    assert response.headers["X-Total-Count"] == "2"

    bad = client.get(
        "/api/v1/structure/master-joint-list",
        headers=admin_headers,
        params={"project_id": project["id"], "sort": "drop_table"},
    )
    assert bad.status_code == 400


@pytest.mark.parametrize("path", PAGINATED_ENDPOINTS)
def test_every_paginated_endpoint_exposes_headers(client, admin_headers, make_project, path):
    project = make_project()
    params = {"project_id": project["id"], "limit": 10}
    response = client.get(path, headers=admin_headers, params=params)
    assert response.status_code == 200, (path, response.text)
    assert response.headers.get("X-Total-Count") == "0"
    assert response.headers.get("X-Page-Limit") == "10"
    assert response.headers.get("X-Page-Skip") == "0"
    assert response.headers.get("X-Page-Sort") == "id"


def test_ndt_status_records_exposes_headers(client, admin_headers, make_project):
    project = make_project()
    response = client.get(
        "/api/v1/structure/ndt-status-records",
        headers=admin_headers,
        params={"project_id": project["id"], "limit": 10},
    )
    assert response.status_code == 200, response.text
    assert response.headers.get("X-Total-Count") == "0"
    assert response.headers.get("X-Page-Limit") == "10"


def test_fitup_and_final_server_filters(client, admin_headers, make_project, db_session):
    project = make_project()
    db_session.add_all([
        StructureFitUpInspection(
            project_id=project["id"], draw_no="DWG-A", joint_no="J-100",
            structure_category="COL", page_no="1", drawing_rev="A",
            part1_piece_mark_no="PM-1", fit_up_report_no="FIT-100",
            fit_up_result="Accepted",
        ),
        StructureFitUpInspection(
            project_id=project["id"], draw_no="DWG-B", joint_no="J-200",
            structure_category="COL", page_no="1", drawing_rev="A",
            part1_piece_mark_no="PM-2", fit_up_report_no="FIT-200",
            fit_up_result="Rejected",
        ),
        StructureFinalInspection(
            project_id=project["id"], draw_no="DWG-A", joint_no="J-100",
            structure_category="COL", page_no="1",
            final_report_no="FIN-100", final_result="accepted",
        ),
        StructureFinalInspection(
            project_id=project["id"], draw_no="DWG-B", joint_no="J-200",
            structure_category="BEAM", page_no="1",
            final_report_no="FIN-200", final_result="rejected",
        ),
    ])
    db_session.flush()
    db_session.add(StructureNDTRequest(
        project_id=project["id"], joint_no="J-100", ndt_type="RT", status="pending",
        final_id=db_session.query(StructureFinalInspection).filter_by(
            project_id=project["id"], joint_no="J-100"
        ).one().id,
    ))
    db_session.commit()

    fitup = client.get(
        "/api/v1/structure/fitup-inspection",
        headers=admin_headers,
        params={
            "project_id": project["id"], "draw_no": "DWG-A",
            "piece_mark": "PM-1", "fit_up_result": "accepted",
        },
    )
    assert fitup.status_code == 200, fitup.text
    assert fitup.headers["X-Total-Count"] == "1"
    assert [row["joint_no"] for row in fitup.json()] == ["J-100"]

    final = client.get(
        "/api/v1/structure/final-inspection",
        headers=admin_headers,
        params={
            "project_id": project["id"], "structure_category": "beam",
            "final_report_no": "FIN-2", "final_result": "rejected",
        },
    )
    assert final.status_code == 200, final.text
    assert final.headers["X-Total-Count"] == "1"
    assert [row["joint_no"] for row in final.json()] == ["J-200"]

    requests = client.get(
        "/api/v1/structure/ndt-requests",
        headers=admin_headers,
        params={"project_id": project["id"], "ndt_type": "RT"},
    )
    assert requests.status_code == 200, requests.text
    assert requests.headers["X-Total-Count"] == "1"
