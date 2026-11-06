"""NDT status/request updates must not fail on unchanged legacy report numbers."""
import pytest


@pytest.fixture
def legacy_status_record(db_session, make_project):
    from app.models import StructureNDTStatusRecord

    project = make_project()
    record = StructureNDTStatusRecord(
        project_id=project["id"],
        final_id=999,
        joint_no="J-LEGACY",
        ndt_type="UT",
        ndt_report_no="UT-001",  # legacy free-text value, not TYPE-REPORT-NNNN
        weld_site="shop weld",
        ndt_result="pending",
        rejected_length=0,
    )
    db_session.add(record)
    db_session.commit()
    db_session.refresh(record)
    return project, record


@pytest.fixture
def legacy_request(db_session, make_project):
    from app.models import StructureNDTRequest

    project = make_project()
    request = StructureNDTRequest(
        project_id=project["id"],
        final_id=998,
        joint_no="J-LEGACY-REQ",
        ndt_type="UT",
        ndt_report_no="UT-002",
        ndt_result="pending",
    )
    db_session.add(request)
    db_session.commit()
    db_session.refresh(request)
    return project, request


def test_editing_other_fields_ignores_legacy_report_number(client, admin_headers, legacy_status_record):
    _project, record = legacy_status_record

    response = client.put(
        f"/api/v1/structure/ndt-status-records/{record.id}",
        headers=admin_headers,
        json={"weld_site": "float weld", "test_length": 123},
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["weld_site"] == "float weld"
    assert body["ndt_report_no"] == "UT-001"
    assert body["test_length"] == 123


def test_changing_to_another_invalid_report_number_is_still_rejected(client, admin_headers, legacy_status_record):
    _project, record = legacy_status_record

    response = client.put(
        f"/api/v1/structure/ndt-status-records/{record.id}",
        headers=admin_headers,
        json={"ndt_report_no": "UT-002"},
    )

    assert response.status_code == 400, response.text
    assert "Invalid NDT report number" in response.json()["detail"]


def test_changing_to_a_valid_report_number_is_accepted(client, admin_headers, legacy_status_record):
    _project, record = legacy_status_record

    response = client.put(
        f"/api/v1/structure/ndt-status-records/{record.id}",
        headers=admin_headers,
        json={"ndt_report_no": "UT-REPORT-0007"},
    )

    assert response.status_code == 200, response.text
    assert response.json()["ndt_report_no"] == "UT-REPORT-0007"


def test_nd_request_edit_ignores_unchanged_legacy_report_number(client, admin_headers, legacy_request):
    _project, request = legacy_request

    response = client.put(
        f"/api/v1/structure/ndt-requests/{request.id}",
        headers=admin_headers,
        json={"weld_size": 880},
    )

    assert response.status_code == 200, response.text
    assert response.json()["ndt_report_no"] == "UT-002"


def test_nd_request_changed_invalid_report_number_is_rejected(client, admin_headers, legacy_request):
    _project, request = legacy_request

    response = client.put(
        f"/api/v1/structure/ndt-requests/{request.id}",
        headers=admin_headers,
        json={"ndt_report_no": "UT-003"},
    )

    assert response.status_code == 400, response.text
