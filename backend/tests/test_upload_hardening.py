"""Upload hardening (SEC-004): size/row caps, magic bytes, macro rejection."""
import io
import zipfile

import pytest

from app.utils.uploads import sanitize_filename

CSV = b"piece_mark_no,material_type,grade,thickness\nP-1,Pipe,A106,10\nP-2,Pipe,A106,12\nP-3,Pipe,A106,14\n"
CSV_TYPE = "text/csv"


def _upload(client, headers, project_id, content, filename="materials.csv", content_type=CSV_TYPE):
    return client.post(
        f"/api/v1/structure/material-register/upload?project_id={project_id}",
        headers=headers,
        files={"file": (filename, io.BytesIO(content), content_type)},
    )


def _macro_xlsx_bytes():
    """Minimal ZIP that looks like a macro-enabled workbook container."""
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr(
            "[Content_Types].xml",
            '<?xml version="1.0"?><Types><Override PartName="/xl/workbook.xml" '
            'ContentType="application/vnd.ms-excel.sheet.macroEnabled.main+xml"/></Types>',
        )
        archive.writestr("xl/workbook.xml", "<workbook/>")
        archive.writestr("xl/vbaProject.bin", b"fake-vba-project")
    return buffer.getvalue()


def test_oversized_upload_returns_413(client, admin_headers, make_project, monkeypatch):
    project = make_project()
    monkeypatch.setenv("UPLOAD_MAX_BYTES", "120")
    response = _upload(client, admin_headers, project["id"], CSV + b"P-4,Pipe,A106,16\n" * 10)
    assert response.status_code == 413, response.text
    assert "too large" in response.json()["detail"].lower()
    assert "maximum upload size" in response.json()["detail"].lower()


def test_xlsm_extension_is_rejected(client, admin_headers, make_project):
    project = make_project()
    response = _upload(
        client,
        admin_headers,
        project["id"],
        b"not relevant",
        filename="materials.xlsm",
        content_type="application/vnd.ms-excel.sheet.macroEnabled.12",
    )
    assert response.status_code == 400, response.text
    assert "macro-enabled" in response.json()["detail"].lower()


def test_renamed_macro_workbook_is_rejected(client, admin_headers, make_project):
    project = make_project()
    response = _upload(
        client,
        admin_headers,
        project["id"],
        _macro_xlsx_bytes(),
        filename="renamed.xlsx",
        content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )
    assert response.status_code == 400, response.text
    assert "macro" in response.json()["detail"].lower() or "vba" in response.json()["detail"].lower()


@pytest.mark.parametrize(
    "filename,content,content_type",
    [
        ("wrong.xlsx", b"just,text\n1,2\n", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"),
        ("wrong.xls", b"PK\x03\x04not-an-ole-file", "application/vnd.ms-excel"),
        ("wrong.csv", b"\x89PNG\r\n\x1a\n\x00\x00", "text/csv"),
        ("binary.csv", b"abc\x00def", "text/csv"),
        ("bad.xlsx", b"PK\x03\x04broken-zip", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"),
    ],
)
def test_wrong_magic_or_malformed_files_return_400(
    client, admin_headers, make_project, filename, content, content_type
):
    project = make_project()
    response = _upload(client, admin_headers, project["id"], content, filename, content_type)
    assert response.status_code == 400, response.text
    assert response.status_code != 500


def test_disallowed_content_type_is_rejected(client, admin_headers, make_project):
    project = make_project()
    response = _upload(client, admin_headers, project["id"], CSV, filename="materials.csv", content_type="application/pdf")
    assert response.status_code == 400, response.text
    assert "content type" in response.json()["detail"].lower()


def test_row_limit_overflow_returns_400(client, admin_headers, make_project, monkeypatch):
    project = make_project()
    monkeypatch.setenv("UPLOAD_MAX_ROWS", "2")
    response = _upload(client, admin_headers, project["id"], CSV)
    assert response.status_code == 400, response.text
    assert "maximum of 2 rows" in response.json()["detail"]


def test_empty_file_is_rejected(client, admin_headers, make_project):
    project = make_project()
    response = _upload(client, admin_headers, project["id"], b"", filename="empty.csv")
    assert response.status_code == 400, response.text
    assert "empty" in response.json()["detail"].lower()


def test_filename_is_sanitized():
    assert sanitize_filename("../../evil<script>.csv") == "evil_script_.csv"
    assert sanitize_filename("C:\\temp\\folder\\good file.xlsx") == "good file.xlsx"
    assert sanitize_filename(None) == "upload"
    assert sanitize_filename("") == "upload"
