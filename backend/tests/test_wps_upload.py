"""WPS register CSV/Excel upload tests."""
import io

import pytest

WPS_URL = "/api/v1/wps-register"
UPLOAD_URL = f"{WPS_URL}/upload"

HEADERS = ["WPS No", "Job Trade", "Position", "Process", "Material Group", "Thickness Range"]


def _csv(rows, headers=None):
    headers = headers or HEADERS
    lines = [','.join('"' + str(h) + '"' for h in headers)]
    lines += [','.join('"' + str(v).replace('"', '""') + '"' for v in row) for row in rows]
    return "\r\n".join(lines).encode("utf-8")


def _upload(client, auth_headers, project_id, content, filename="wps.csv",
            content_type="text/csv"):
    return client.post(
        UPLOAD_URL,
        headers=auth_headers,
        params={"project_id": project_id},
        files={"file": (filename, io.BytesIO(content), content_type)},
    )


def _list(client, auth_headers, project_id):
    response = client.get(WPS_URL, headers=auth_headers, params={"project_id": project_id, "limit": 100})
    assert response.status_code == 200, response.text
    return response.json()


def test_upload_table_columns(client, admin_headers, make_project):
    project = make_project()

    response = _upload(client, admin_headers, project["id"], _csv([
        ["WPS-001", "structure", "3G", "SMAW,FCAW", "CS", "3-25mm"],
        ["WPS-002", "pipe", "6G", "GTAW", "SS", "6-20mm"],
    ]))

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["created"] == 2, body
    assert body["updated"] == 0
    assert not body["errors"], body

    rows = {r["wps_no"]: r for r in _list(client, admin_headers, project["id"])}
    assert set(rows) == {"WPS-001", "WPS-002"}
    assert rows["WPS-001"]["job_trade"] == "structure"
    assert rows["WPS-001"]["position"] == "3G"
    assert rows["WPS-001"]["process"] == "SMAW,FCAW"
    assert rows["WPS-001"]["material_group"] == "CS"
    assert rows["WPS-001"]["thickness_range"] == "3-25mm"
    assert rows["WPS-001"]["status"] == "active"
    assert rows["WPS-002"]["job_trade"] == "pipe"


def test_reupload_updates_instead_of_duplicating(client, admin_headers, make_project):
    project = make_project()
    assert _upload(client, admin_headers, project["id"], _csv([
        ["WPS-001", "structure", "3G", "SMAW", "CS", "3-25mm"],
    ])).status_code == 200

    response = _upload(client, admin_headers, project["id"], _csv([
        ["WPS-001", "structure", "4G", "FCAW", "CS", "6-30mm"],
    ]))

    assert response.status_code == 200, response.text
    assert response.json()["updated"] == 1
    rows = _list(client, admin_headers, project["id"])
    assert len(rows) == 1
    assert rows[0]["position"] == "4G"
    assert rows[0]["process"] == "FCAW"
    assert rows[0]["thickness_range"] == "6-30mm"


def test_upload_accepts_status_column(client, admin_headers, make_project):
    project = make_project()
    headers = HEADERS + ["Status"]

    response = _upload(client, admin_headers, project["id"], _csv([
        ["WPS-010", "structure", "3G", "SMAW", "CS", "3-25mm", "Inactive"],
    ], headers=headers))

    assert response.status_code == 200, response.text
    assert not response.json()["errors"], response.json()
    assert _list(client, admin_headers, project["id"])[0]["status"] == "inactive"


def test_upload_excel(client, admin_headers, make_project):
    pd = pytest.importorskip("pandas")
    project = make_project()
    frame = pd.DataFrame(
        [["WPS-020", "structure", "3G", "SMAW", "CS", "3-25mm"]],
        columns=HEADERS,
    )
    buffer = io.BytesIO()
    frame.to_excel(buffer, index=False)

    response = _upload(
        client, admin_headers, project["id"], buffer.getvalue(),
        filename="wps.xlsx",
        content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )

    assert response.status_code == 200, response.text
    assert response.json()["created"] == 1
    rows = _list(client, admin_headers, project["id"])
    assert rows[0]["wps_no"] == "WPS-020"


def test_missing_wps_no_reports_row_error(client, admin_headers, make_project):
    project = make_project()

    response = _upload(client, admin_headers, project["id"], _csv([
        ["", "structure", "3G", "SMAW", "CS", "3-25mm"],
        ["WPS-030", "structure", "3G", "SMAW", "CS", "3-25mm"],
    ]))

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["created"] == 1
    assert body["errors"] and "wps_no required" in body["errors"][0]


def test_upload_requires_admin(client, make_user, make_project):
    project = make_project()
    _user, inspector_headers = make_user(role="inspector")

    response = _upload(client, inspector_headers, project["id"], _csv([
        ["WPS-040", "structure", "3G", "SMAW", "CS", "3-25mm"],
    ]))

    assert response.status_code == 403, response.text
