"""Welder register CSV/Excel upload tests."""
import io

import pytest

WELDER_URL = "/api/v1/welder-register"
UPLOAD_URL = f"{WELDER_URL}/upload"

HEADERS = [
    "Welder No",
    "Name",
    "Qualification",
    "Material",
    "Thickness Range",
    "Process",
    "Position",
]


def _csv(rows, headers=None):
    headers = headers or HEADERS
    lines = [','.join('"' + str(h) + '"' for h in headers)]
    lines += [','.join('"' + str(v).replace('"', '""') + '"' for v in row) for row in rows]
    return "\r\n".join(lines).encode("utf-8")


def _upload(client, auth_headers, project_id, content, filename="welder.csv",
            content_type="text/csv"):
    return client.post(
        UPLOAD_URL,
        headers=auth_headers,
        params={"project_id": project_id},
        files={"file": (filename, io.BytesIO(content), content_type)},
    )


def _list(client, auth_headers, project_id):
    response = client.get(WELDER_URL, headers=auth_headers, params={"project_id": project_id, "limit": 100})
    assert response.status_code == 200, response.text
    return response.json()


def test_upload_table_columns(client, admin_headers, make_project):
    project = make_project()

    response = _upload(client, admin_headers, project["id"], _csv([
        ["W-001", "John Doe", "Structure", "CS", "3-25mm", "SMAW,FCAW", "3G"],
        ["W-002", "Jane Roe", "PIPE", "SS", "6-20mm", "GTAW", "6G"],
    ]))

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["created"] == 2, body
    assert body["updated"] == 0
    assert not body["errors"], body

    rows = {r["welder_no"]: r for r in _list(client, admin_headers, project["id"])}
    assert set(rows) == {"W-001", "W-002"}
    assert rows["W-001"]["welder_name"] == "John Doe"
    assert rows["W-001"]["qualification"] == "Structure"
    assert rows["W-001"]["qualified_material"] == "CS"
    assert rows["W-001"]["thickness_range"] == "3-25mm"
    assert rows["W-001"]["weld_process"] == "SMAW,FCAW"
    assert rows["W-001"]["qualified_position"] == "3G"
    assert rows["W-001"]["status"] == "active"
    assert rows["W-002"]["qualified_position"] == "6G"


def test_reupload_updates_instead_of_duplicating(client, admin_headers, make_project):
    project = make_project()
    assert _upload(client, admin_headers, project["id"], _csv([
        ["W-001", "John Doe", "Structure", "CS", "3-25mm", "SMAW", "3G"],
    ])).status_code == 200

    response = _upload(client, admin_headers, project["id"], _csv([
        ["W-001", "John Doe", "Structure", "CS", "6-30mm", "SMAW", "3G"],
    ]))

    assert response.status_code == 200, response.text
    assert response.json()["updated"] == 1
    rows = _list(client, admin_headers, project["id"])
    assert len(rows) == 1
    assert rows[0]["thickness_range"] == "6-30mm"
    assert rows[0]["weld_process"] == "SMAW"
    assert rows[0]["qualified_position"] == "3G"


def test_upload_accepts_validity_and_status_columns(client, admin_headers, make_project):
    project = make_project()
    headers = HEADERS + ["Validity", "Status"]

    response = _upload(client, admin_headers, project["id"], _csv([
        ["W-010", "Ann Lee", "Structure", "CS", "3-25mm", "SMAW", "3G", "01/06/26", "Inactive"],
    ], headers=headers))

    assert response.status_code == 200, response.text
    assert not response.json()["errors"], response.json()
    row = _list(client, admin_headers, project["id"])[0]
    assert row["validity"] == "01/06/26"
    assert row["status"] == "inactive"


def test_upload_excel(client, admin_headers, make_project):
    pd = pytest.importorskip("pandas")
    project = make_project()
    frame = pd.DataFrame(
        [["W-020", "Excel Welder", "Structure", "CS", "3-25mm", "SMAW", "3G"]],
        columns=HEADERS,
    )
    buffer = io.BytesIO()
    frame.to_excel(buffer, index=False)

    response = _upload(
        client, admin_headers, project["id"], buffer.getvalue(),
        filename="welder.xlsx",
        content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )

    assert response.status_code == 200, response.text
    assert response.json()["created"] == 1
    rows = _list(client, admin_headers, project["id"])
    assert rows[0]["welder_no"] == "W-020"


def test_duplicate_composite_key_in_same_file_is_upserted(client, admin_headers, make_project):
    project = make_project()

    response = _upload(client, admin_headers, project["id"], _csv([
        ["W-050", "First Name", "Structure", "CS", "3-25mm", "SMAW", "3G"],
        ["W-050", "Second Name", "Structure", "CS", "6-30mm", "SMAW", "3G"],
    ]))

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["created"] == 1, body
    assert body["updated"] == 1
    assert not body["errors"], body
    rows = _list(client, admin_headers, project["id"])
    assert len(rows) == 1
    assert rows[0]["welder_name"] == "Second Name"
    assert rows[0]["qualified_position"] == "3G"


def test_same_welder_with_different_process_or_position_is_kept(client, admin_headers, make_project):
    project = make_project()

    response = _upload(client, admin_headers, project["id"], _csv([
        ["W-055", "Multi Qual", "Structure", "CS", "3-25mm", "SMAW", "3G"],
        ["W-055", "Multi Qual", "Structure", "CS", "3-25mm", "FCAW", "3G"],
        ["W-055", "Multi Qual", "Structure", "CS", "3-25mm", "SMAW", "4G"],
    ]))

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["created"] == 3, body
    assert body["updated"] == 0
    assert len(_list(client, admin_headers, project["id"])) == 3


def test_repeated_header_row_is_skipped(client, admin_headers, make_project):
    project = make_project()
    content = _csv([
        ["W-060", "Ann", "Structure", "CS", "3-25mm", "SMAW", "3G"],
    ])
    # Append a repeated header row, as paged Excel/CSV exports often do.
    content += b"\r\n" + _csv([])

    response = _upload(client, admin_headers, project["id"], content)

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["created"] == 1, body
    assert body["updated"] == 0
    assert not body["errors"], body
    assert [r["welder_no"] for r in _list(client, admin_headers, project["id"])] == ["W-060"]


def test_missing_welder_no_reports_row_error(client, admin_headers, make_project):
    project = make_project()

    response = _upload(client, admin_headers, project["id"], _csv([
        ["", "No Number", "Structure", "CS", "3-25mm", "SMAW", "3G"],
        ["W-030", "Good Row", "Structure", "CS", "3-25mm", "SMAW", "3G"],
    ]))

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["created"] == 1
    assert body["errors"] and "welder_no required" in body["errors"][0]


def test_upload_requires_admin(client, make_user, make_project):
    project = make_project()
    _user, inspector_headers = make_user(role="inspector")

    response = _upload(client, inspector_headers, project["id"], _csv([
        ["W-040", "Blocked", "Structure", "CS", "3-25mm", "SMAW", "3G"],
    ]))

    assert response.status_code == 403, response.text
