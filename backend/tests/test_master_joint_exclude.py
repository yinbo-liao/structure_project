"""Master joint list exclude_with_fitup query behaviour."""


def _create_joint(client, headers, project_id, joint_no):
    response = client.post(
        "/api/v1/structure/master-joint-list",
        headers=headers,
        json={
            "project_id": project_id,
            "block_no": "BLK-1",
            "draw_no": "DWG-1",
            "structure_category": "S",
            "page_no": "1",
            "drawing_rev": "A",
            "joint_no": joint_no,
        },
    )
    assert response.status_code == 200, response.text
    return response.json()


def test_exclude_with_fitup_omits_only_matching_joints(client, admin_headers, make_project):
    project = make_project("exclude-fitup")
    joint_a = _create_joint(client, admin_headers, project["id"], "J-1")
    _create_joint(client, admin_headers, project["id"], "J-2")

    fitup = client.post(
        "/api/v1/structure/fitup-inspection",
        headers=admin_headers,
        json={
            "project_id": project["id"],
            "block_no": "BLK-1",
            "draw_no": "DWG-1",
            "structure_category": "S",
            "page_no": "1",
            "drawing_rev": "A",
            "joint_no": "J-1",
            "fitup_result": "Accepted",
        },
    )
    assert fitup.status_code == 200, fitup.text

    all_joints = client.get(
        "/api/v1/structure/master-joint-list",
        headers=admin_headers,
        params={"project_id": project["id"]},
    )
    assert all_joints.status_code == 200, all_joints.text
    assert {row["joint_no"] for row in all_joints.json()} == {"J-1", "J-2"}

    filtered = client.get(
        "/api/v1/structure/master-joint-list",
        headers=admin_headers,
        params={"project_id": project["id"], "exclude_with_fitup": True},
    )
    assert filtered.status_code == 200, filtered.text
    remaining = [row["joint_no"] for row in filtered.json()]
    assert remaining == ["J-2"]
    assert joint_a["joint_no"] == "J-1"
