"""Dashboard summary must use recorded rejected lengths, not whole test lengths.

A 1100 mm RT test that rejects a 200 mm repair contributes 1100 mm to the
tested length and only 200 mm to the rejected length.  The dashboard, the
project selection page and the NDT status screen all read these numbers, so
they must agree.
"""
from app.models import (
    NDTTypes,
    NDTTest,
    StructureFinalInspection,
    StructureNDTStatusRecord,
)


def _seed_project(db_session, project_id):
    finals = [
        StructureFinalInspection(
            project_id=project_id, joint_no='J-1', welder_no='W-1',
            final_result='accepted', weld_length=2400,
        ),
        StructureFinalInspection(
            project_id=project_id, joint_no='J-2', welder_no='W-1',
            final_result='accepted', weld_length=1100,
        ),
    ]
    db_session.add_all(finals)
    db_session.flush()

    db_session.add_all([
        StructureNDTStatusRecord(
            project_id=project_id, final_id=finals[0].id, ndt_type='RT',
            ndt_result='accepted', rejected_length=0, weld_length=2400,
        ),
        StructureNDTStatusRecord(
            project_id=project_id, final_id=finals[1].id, ndt_type='RT',
            ndt_result='rejected', rejected_length=200, weld_length=1100,
        ),
        NDTTest(
            project_id=project_id, project_type='structure', final_id=finals[0].id,
            method=NDTTypes.RT, result='accepted', test_length=2400,
        ),
        NDTTest(
            project_id=project_id, project_type='structure', final_id=finals[1].id,
            method=NDTTypes.RT, result='rejected', test_length=1100,
        ),
    ])
    db_session.commit()
    return finals


def test_summary_reject_rate_uses_recorded_rejected_length(
    client, admin_headers, make_project, db_session
):
    project = make_project()
    _seed_project(db_session, project['id'])

    response = client.get(
        f"/api/v1/projects/{project['id']}/summary", headers=admin_headers
    )
    assert response.status_code == 200, response.text
    body = response.json()

    rt = body['ndt_weld_lengths_by_method']['RT']
    assert rt['tested_mm'] == 3500
    assert rt['rejected_mm'] == 200
    assert rt['accepted_mm'] == 3300
    assert body['ndt_success_rates']['RT'] == 94.29

    # Project-level totals used by the project selection page
    assert body['weld_reject_length_total'] == 200
    assert body['weld_accept_length_total'] == 3300

    # Welder performance uses the same rejected length
    welder = body['welder_performance_top10'][0]
    assert welder['welder_no'] == 'W-1'
    assert welder['total_mm'] == 3500
    assert welder['rejected_mm'] == 200
    assert welder['reject_rate'] == 5.71


def test_rejected_length_is_capped_at_test_length(
    client, admin_headers, make_project, db_session
):
    project = make_project()
    final = StructureFinalInspection(
        project_id=project['id'], joint_no='J-9', welder_no='W-9',
        final_result='accepted', weld_length=500,
    )
    db_session.add(final)
    db_session.flush()
    db_session.add_all([
        StructureNDTStatusRecord(
            project_id=project['id'], final_id=final.id, ndt_type='UT',
            ndt_result='rejected', rejected_length=900, weld_length=500,
        ),
        NDTTest(
            project_id=project['id'], project_type='structure', final_id=final.id,
            method=NDTTypes.UT, result='rejected', test_length=500,
        ),
    ])
    db_session.commit()

    body = client.get(
        f"/api/v1/projects/{project['id']}/summary", headers=admin_headers
    ).json()

    ut = body['ndt_weld_lengths_by_method']['UT']
    assert ut['rejected_mm'] == 500
    assert body['ndt_success_rates']['UT'] == 0.0
