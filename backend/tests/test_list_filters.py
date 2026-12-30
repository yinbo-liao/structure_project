"""Server-side list filters and stable (project_id, id) pagination order."""
from app.models import (
    StructureMasterJointList,
    StructureMaterialRegister,
    WelderRegister,
    WPSRegister,
)


def test_material_register_filters_and_pagination(client, admin_headers, make_project, db_session):
    project = make_project()
    rows = [
        StructureMaterialRegister(project_id=project["id"], piece_mark_no="PM-A1", material_type="Plate", heat_no="H-1", inspection_status="accepted"),
        StructureMaterialRegister(project_id=project["id"], piece_mark_no="PM-A2", material_type="Pipe", heat_no="H-2", inspection_status="inspected"),
        StructureMaterialRegister(project_id=project["id"], piece_mark_no="PM-B1", material_type="Plate", heat_no="H-3", inspection_status="pending"),
    ]
    db_session.add_all(rows)
    db_session.commit()

    page_one = client.get(
        "/api/v1/structure/material-register",
        headers=admin_headers,
        params={"project_id": project["id"], "limit": 2, "skip": 0},
    )
    assert page_one.status_code == 200
    assert [row["piece_mark_no"] for row in page_one.json()] == ["PM-A1", "PM-A2"]

    page_two = client.get(
        "/api/v1/structure/material-register",
        headers=admin_headers,
        params={"project_id": project["id"], "limit": 2, "skip": 2},
    )
    assert [row["piece_mark_no"] for row in page_two.json()] == ["PM-B1"]

    filtered = client.get(
        "/api/v1/structure/material-register",
        headers=admin_headers,
        params={
            "project_id": project["id"],
            "piece_mark_no": "a",
            "inspection_status": "accepted",
        },
    )
    # "accepted" matches legacy "inspected" too; piece filter applies server-side.
    assert [row["piece_mark_no"] for row in filtered.json()] == ["PM-A1", "PM-A2"]

    by_type = client.get(
        "/api/v1/structure/material-register",
        headers=admin_headers,
        params={
            "project_id": project["id"],
            "piece_mark_no": "a",
            "material_type": "plate",
        },
    )
    assert [row["piece_mark_no"] for row in by_type.json()] == ["PM-A1"]

    by_heat = client.get(
        "/api/v1/structure/material-register",
        headers=admin_headers,
        params={"project_id": project["id"], "heat_no": "H-3"},
    )
    assert [row["piece_mark_no"] for row in by_heat.json()] == ["PM-B1"]


def test_master_joint_contains_filters_and_stable_order(client, admin_headers, make_project, db_session):
    project = make_project()
    db_session.add_all([
        StructureMasterJointList(project_id=project["id"], joint_no="J-100", draw_no="DWG-A", structure_category="COL", page_no="1", drawing_rev="A", block_no="B-1", inspection_category="type-I", fit_up_report_no="FIT-1"),
        StructureMasterJointList(project_id=project["id"], joint_no="J-200", draw_no="DWG-B", structure_category="BEAM", page_no="1", drawing_rev="A", block_no="B-2", inspection_category="Special", fit_up_report_no="FIT-2"),
        StructureMasterJointList(project_id=project["id"], joint_no="J-300", draw_no="DWG-C", structure_category="COL", page_no="1", drawing_rev="A", block_no="B-3", inspection_category="type-I", fit_up_report_no="FIT-3"),
    ])
    db_session.commit()

    first = client.get(
        "/api/v1/structure/master-joint-list",
        headers=admin_headers,
        params={"project_id": project["id"], "limit": 2},
    )
    assert [row["joint_no"] for row in first.json()] == ["J-100", "J-200"]
    second = client.get(
        "/api/v1/structure/master-joint-list",
        headers=admin_headers,
        params={"project_id": project["id"], "limit": 2, "skip": 2},
    )
    assert [row["joint_no"] for row in second.json()] == ["J-300"]

    filtered = client.get(
        "/api/v1/structure/master-joint-list",
        headers=admin_headers,
        params={
            "project_id": project["id"],
            "inspection_category_contains": "type-i",
            "draw_no_contains": "DWG-",
            "block_no_contains": "B-",
        },
    )
    assert [row["joint_no"] for row in filtered.json()] == ["J-100", "J-300"]

    by_joint = client.get(
        "/api/v1/structure/master-joint-list",
        headers=admin_headers,
        params={"project_id": project["id"], "joint_no_contains": "200"},
    )
    assert [row["joint_no"] for row in by_joint.json()] == ["J-200"]


def test_wps_and_welder_server_filters(client, admin_headers, make_project, db_session):
    project = make_project()
    db_session.add_all([
        WPSRegister(project_id=project["id"], wps_no="WPS-S1", job_trade="structure"),
        WPSRegister(project_id=project["id"], wps_no="WPS-P1", job_trade="pipe"),
        WelderRegister(project_id=project["id"], welder_no="W-S1", qualification="Structure", status="active", weld_process="GTAW", qualified_position="2G"),
        WelderRegister(project_id=project["id"], welder_no="W-P1", qualification="pipe", status="invalid", weld_process="GTAW", qualified_position="2G"),
    ])
    db_session.commit()

    wps = client.get(
        "/api/v1/wps-register",
        headers=admin_headers,
        params={"project_id": project["id"], "job_trade": "pipe"},
    )
    assert [row["wps_no"] for row in wps.json()] == ["WPS-P1"]

    welders = client.get(
        "/api/v1/welder-register",
        headers=admin_headers,
        params={"project_id": project["id"], "qualification": "pipe"},
    )
    assert [row["welder_no"] for row in welders.json()] == ["W-P1"]

    active = client.get(
        "/api/v1/welder-register",
        headers=admin_headers,
        params={"project_id": project["id"], "status": "active"},
    )
    assert [row["welder_no"] for row in active.json()] == ["W-S1"]
