"""Structure-category handling for the material register (create/upload/update)."""
import io

MATERIAL_URL = "/api/v1/structure/material-register"
UPLOAD_URL = f"{MATERIAL_URL}/upload"

HEADERS = [
    "Piece Mark No", "Material Type", "Grade", "Thickness", "Heat No",
    "Structure Category", "Structure Spec", "Drawing No", "Drawing Rev",
    "Block No", "Material Report No", "Inspection Status",
]


def _csv(rows, headers=None):
    headers = headers or HEADERS
    lines = [','.join('"' + str(h) + '"' for h in headers)]
    lines += [','.join('"' + str(v).replace('"', '""') + '"' for v in row) for row in rows]
    return "\r\n".join(lines).encode("utf-8")


def _row(piece_mark, category="Type-I"):
    values = {
        "Piece Mark No": piece_mark,
        "Material Type": "Plate",
        "Grade": "S355",
        "Thickness": "12",
        "Heat No": "H-1",
        "Structure Category": category,
        "Structure Spec": "Beam",
        "Drawing No": "DWG-1",
        "Drawing Rev": "A",
        "Block No": "B1",
        "Material Report No": "MR-1",
        "Inspection Status": "pending",
    }
    return [values[h] for h in HEADERS]


def _upload(client, headers, project_id, rows):
    return client.post(
        UPLOAD_URL,
        headers=headers,
        params={"project_id": project_id},
        files={"file": ("materials.csv", io.BytesIO(_csv(rows)), "text/csv")},
    )


def _materials(client, headers, project_id):
    response = client.get(MATERIAL_URL, headers=headers, params={"project_id": project_id, "limit": 100})
    assert response.status_code == 200, response.text
    return response.json()


def test_upload_accepts_master_joint_category_spellings(client, admin_headers, make_project):
    project = make_project()
    rows = [
        _row("PM-1", "Type-I"),
        _row("PM-2", "Type-II"),
        _row("PM-3", "Type-III"),
        _row("PM-4", "Special"),
    ]

    response = _upload(client, admin_headers, project["id"], rows)

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["created"] == 4, body
    assert not body["errors"], body
    categories = {m["piece_mark_no"]: m["structure_category"] for m in _materials(client, admin_headers, project["id"])}
    assert categories == {
        "PM-1": "type-I", "PM-2": "type-II", "PM-3": "type-III", "PM-4": "Special",
    }


def test_upload_accepts_loose_category_spellings(client, admin_headers, make_project):
    project = make_project()

    response = _upload(client, admin_headers, project["id"], [
        _row("PM-1", "TYPE II"),
        _row("PM-2", "type 3"),
        _row("PM-3", "special"),
    ])

    assert response.status_code == 200, response.text
    assert not response.json()["errors"], response.json()
    categories = {m["piece_mark_no"]: m["structure_category"] for m in _materials(client, admin_headers, project["id"])}
    assert categories == {"PM-1": "type-II", "PM-2": "type-III", "PM-3": "Special"}


def test_upload_still_rejects_unknown_category(client, admin_headers, make_project):
    project = make_project()

    response = _upload(client, admin_headers, project["id"], [_row("PM-1", "Type-IV")])

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["created"] == 0
    assert "structure_category" in body["errors"][0]


def test_create_normalizes_category(client, admin_headers, make_project):
    project = make_project()

    response = client.post(
        MATERIAL_URL,
        headers=admin_headers,
        json={
            "project_id": project["id"],
            "piece_mark_no": "PM-10",
            "structure_category": "Type-II",
        },
    )

    assert response.status_code == 200, response.text
    assert response.json()["structure_category"] == "type-II"


def test_update_normalizes_category(client, admin_headers, make_project):
    project = make_project()
    created = client.post(
        MATERIAL_URL,
        headers=admin_headers,
        json={"project_id": project["id"], "piece_mark_no": "PM-20", "structure_category": "type-I"},
    )
    assert created.status_code == 200, created.text
    material_id = created.json()["id"]

    response = client.put(
        f"{MATERIAL_URL}/{material_id}",
        headers=admin_headers,
        json={"structure_category": "TYPE III"},
    )

    assert response.status_code == 200, response.text
    assert response.json()["structure_category"] == "type-III"
