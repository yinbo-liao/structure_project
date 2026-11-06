"""Upload-format tests for the master joint list CSV/Excel importer."""
import io

import pytest

UPLOAD_URL = "/api/v1/structure/master-joint-list/upload"
LIST_URL = "/api/v1/structure/master-joint-list"

# The header set produced by the frontend "Download" action.
DOWNLOAD_HEADERS = [
    "Block no", "Drawing No", "Drawing Rev", "Page No", "Joint No", "Weld Type",
    "Thickness", "Structure Category", "Part 1 Piece Mark", "Part 2 Piece Mark",
    "Inspection Category", "Weld Length", "Fit Up Report No", "Final Report No",
]

ROW = ["B1", "DWG-100", "A", "1", "J-001", "BW", "12", "Structure", "P-1", "P-2",
       "type-I", "120.5", "", ""]


def _csv(rows, headers=None, delimiter=",", bom=False, quote=True):
    headers = headers or DOWNLOAD_HEADERS
    def fmt(value):
        if quote:
            return '"' + str(value).replace('"', '""') + '"'
        return str(value)
    lines = [delimiter.join(fmt(h) for h in headers)]
    lines += [delimiter.join(fmt(v) for v in row) for row in rows]
    text = "\r\n".join(lines) + "\r\n"
    return ("﻿" if bom else "").encode("utf-8") + text.encode("utf-8")


def _upload(client, headers, project_id, content, filename="master.csv", content_type="text/csv"):
    return client.post(
        UPLOAD_URL,
        headers=headers,
        params={"project_id": project_id},
        files={"file": (filename, io.BytesIO(content), content_type)},
    )


def _list(client, headers, project_id):
    response = client.get(LIST_URL, headers=headers, params={"project_id": project_id, "limit": 100})
    assert response.status_code == 200, response.text
    return response.json()


def test_upload_download_style_csv_round_trips(client, admin_headers, make_project):
    project = make_project()

    response = _upload(client, admin_headers, project["id"], _csv([ROW], bom=True))

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["created_count"] == 1
    assert not body["errors"]

    joints = _list(client, admin_headers, project["id"])
    assert len(joints) == 1
    joint = joints[0]
    assert joint["block_no"] == "B1"
    assert joint["draw_no"] == "DWG-100"
    assert joint["drawing_rev"] == "A"
    assert joint["page_no"] == "1"
    assert joint["joint_no"] == "J-001"
    assert joint["weld_length"] == pytest.approx(120.5)
    assert joint["part1_piece_mark_no"] == "P-1"
    assert joint["part2_piece_mark_no"] == "P-2"
    assert joint["inspection_category"] == "type-I"


def test_upload_tab_separated_csv(client, admin_headers, make_project):
    project = make_project()

    response = _upload(client, admin_headers, project["id"], _csv([ROW], delimiter="\t"))

    assert response.status_code == 200, response.text
    assert response.json()["created_count"] == 1
    assert len(_list(client, admin_headers, project["id"])) == 1


def test_upload_semicolon_separated_csv(client, admin_headers, make_project):
    project = make_project()

    response = _upload(client, admin_headers, project["id"], _csv([ROW], delimiter=";"))

    assert response.status_code == 200, response.text
    assert response.json()["created_count"] == 1


def test_upload_headers_with_padding_and_punctuation(client, admin_headers, make_project):
    project = make_project()
    headers = [
        " Block no. ", "Drawing No.", "Drawing  Rev", "Page No.",
        "Joint No", "Weld Type", "Thickness (mm)", "Structure Category",
        "Part 1 Piece Mark", "Part 2 Piece Mark", "Inspection Category",
        "Weld Length (mm)",
    ]
    values = ["B1", "DWG-100", "A", "1", "J-001", "BW", "12", "Structure",
              "P-1", "P-2", "type-I", "120.5"]

    response = _upload(client, admin_headers, project["id"], _csv([values], headers=headers))

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["created_count"] == 1, body
    joints = _list(client, admin_headers, project["id"])
    assert joints[0]["joint_no"] == "J-001"


def test_reupload_updates_instead_of_duplicating(client, admin_headers, make_project):
    project = make_project()

    assert _upload(client, admin_headers, project["id"], _csv([ROW])).status_code == 200

    updated = list(ROW)
    updated[0] = "B2"
    updated[11] = "150"
    response = _upload(client, admin_headers, project["id"], _csv([updated]))

    assert response.status_code == 200, response.text
    assert response.json()["created_count"] == 1
    joints = _list(client, admin_headers, project["id"])
    assert len(joints) == 1
    assert joints[0]["block_no"] == "B2"
    assert joints[0]["weld_length"] == pytest.approx(150.0)


def test_upload_utf16_csv(client, admin_headers, make_project):
    project = make_project()
    text = _csv([ROW], bom=True).decode("utf-8")

    response = _upload(client, admin_headers, project["id"], text.encode("utf-16"))

    assert response.status_code == 200, response.text
    assert response.json()["created_count"] == 1


def test_upload_space_aligned_csv(client, admin_headers, make_project):
    project = make_project()
    header = "   ".join(DOWNLOAD_HEADERS)
    values = "   ".join(ROW)
    content = f"{header}\r\n{values}\r\n".encode("utf-8")

    response = _upload(client, admin_headers, project["id"], content)

    assert response.status_code == 200, response.text
    assert response.json()["created_count"] == 1
    joints = _list(client, admin_headers, project["id"])
    assert joints[0]["joint_no"] == "J-001"


def test_upload_excel_leaves_blank_optionals_empty(client, admin_headers, make_project):
    pd = pytest.importorskip("pandas")
    project = make_project()
    frame = pd.DataFrame([ROW], columns=DOWNLOAD_HEADERS)
    buffer = io.BytesIO()
    frame.to_excel(buffer, index=False)

    response = _upload(
        client,
        admin_headers,
        project["id"],
        buffer.getvalue(),
        filename="master.xlsx",
        content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )

    assert response.status_code == 200, response.text
    assert response.json()["created_count"] == 1
    joint = _list(client, admin_headers, project["id"])[0]
    assert joint["fit_up_report_no"] is None
    assert joint["weld_length"] == pytest.approx(120.5)


def test_upload_normalizes_inspection_category(client, admin_headers, make_project):
    project = make_project()
    values = list(ROW)
    values[10] = "Type-I"

    response = _upload(client, admin_headers, project["id"], _csv([values]))

    assert response.status_code == 200, response.text
    joints = _list(client, admin_headers, project["id"])
    assert joints[0]["inspection_category"] == "type-I"


def test_list_tolerates_legacy_inspection_category(client, admin_headers, make_project, db_session):
    from app.models import StructureMasterJointList

    project = make_project()
    db_session.add_all([
        StructureMasterJointList(
            project_id=project["id"], draw_no="DWG-1", structure_category="S",
            page_no="1", drawing_rev="A", joint_no="LEGACY-1", inspection_category="Type-I",
        ),
        StructureMasterJointList(
            project_id=project["id"], draw_no="DWG-1", structure_category="S",
            page_no="1", drawing_rev="A", joint_no="LEGACY-2", inspection_category="Type-IV",
        ),
    ])
    db_session.commit()

    response = client.get(LIST_URL, headers=admin_headers, params={"project_id": project["id"]})

    assert response.status_code == 200, response.text
    categories = {row["joint_no"]: row["inspection_category"] for row in response.json()}
    assert categories["LEGACY-1"] == "type-I"
    assert categories["LEGACY-2"] == "Type-IV"


def test_missing_required_column_reports_the_missing_names(client, admin_headers, make_project):
    project = make_project()
    pairs = [(h, v) for h, v in zip(DOWNLOAD_HEADERS, ROW) if h not in {"Drawing No", "Page No"}]
    headers = [h for h, _ in pairs]
    values = [v for _, v in pairs]

    response = _upload(client, admin_headers, project["id"], _csv([values], headers=headers))

    assert response.status_code == 400, response.text
    detail = response.json()["detail"]
    assert "draw_no" in detail
    assert "page_no" in detail
    assert "joint_no" not in detail
