"""Shared, defensive validation for uploaded tabular files (SEC-004).

All Excel/CSV import endpoints go through :func:`prepare_upload`, which:
- rejects macro-enabled workbooks and unsupported extensions/content types;
- reads at most ``UPLOAD_MAX_BYTES`` + 1 bytes (bounded memory) and returns 413
  when the cap is exceeded;
- validates the real file signature (CSV text / XLSX zip workbook / XLS OLE),
  including detecting macro-enabled XLSX containers even when renamed;
- sanitizes the client-supplied filename;
- enforces ``UPLOAD_MAX_ROWS`` on parsed records via :func:`enforce_row_limit`.
"""
from __future__ import annotations

import io
import os
import re
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Tuple

from fastapi import HTTPException, UploadFile

DEFAULT_MAX_UPLOAD_BYTES = 15 * 1024 * 1024  # 15 MB
DEFAULT_MAX_UPLOAD_ROWS = 10_000
ALLOWED_EXTENSIONS = {".csv", ".xlsx", ".xls"}
ALLOWED_CONTENT_TYPES = {
    "",
    "application/octet-stream",
    "text/csv",
    "text/plain",
    "application/csv",
    "application/vnd.ms-excel",
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
}
OLE_MAGIC = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
_ZIP_MAGIC = b"PK\x03\x04"
_SIGNATURES = (
    b"%PDF",
    b"\x7fELF",
    b"MZ",
    b"\x89PNG\r\n\x1a\n",
    b"\xff\xd8\xff",
    b"GIF8",
    b"RIFF",
    b"<html",
    b"<!doctype html",
)


@dataclass(frozen=True)
class UploadPayload:
    raw: bytes
    filename: str
    extension: str
    content_type: str


def _env_int(primary: str, alias: str, default: int) -> int:
    raw = os.getenv(primary, os.getenv(alias, "")).strip()
    if not raw:
        return default
    try:
        value = int(raw)
    except ValueError:
        return default
    return value if value > 0 else default


def max_upload_bytes() -> int:
    return _env_int("UPLOAD_MAX_BYTES", "MAX_UPLOAD_BYTES", DEFAULT_MAX_UPLOAD_BYTES)


def max_upload_rows() -> int:
    return _env_int("UPLOAD_MAX_ROWS", "MAX_UPLOAD_ROWS", DEFAULT_MAX_UPLOAD_ROWS)


def sanitize_filename(filename: str | None) -> str:
    """Strip paths/control characters and keep a short printable name."""
    base = Path(str(filename or "")).name
    base = re.sub(r"[\x00-\x1f\x7f]", "", base).strip()
    base = re.sub(r"[^A-Za-z0-9._ ()-]", "_", base)
    base = base.strip(" .") or "upload"
    if len(base) > 200:
        stem, dot, ext = base.rpartition(".")
        if dot and stem:
            base = f"{stem[: 200 - len(ext) - 1]}.{ext}"
        else:
            base = base[:200]
    return base


def _raise_unsupported(filename: str) -> None:
    lower = filename.lower()
    if lower.endswith(".xlsm"):
        raise HTTPException(
            status_code=400,
            detail="Macro-enabled workbooks (.xlsm) are not allowed. Save as .xlsx or CSV and upload again.",
        )
    raise HTTPException(
        status_code=400,
        detail=f"Unsupported file format for {filename!r}. Use .csv, .xlsx, or .xls (macro-enabled .xlsm is rejected).",
    )


def _validate_csv_magic(raw: bytes, filename: str) -> None:
    if not raw:
        raise HTTPException(status_code=400, detail=f"Uploaded file {filename!r} is empty.")
    is_utf16 = raw[:2] in (b"\xff\xfe", b"\xfe\xff")
    if not is_utf16 and b"\x00" in raw[:4096]:
        raise HTTPException(status_code=400, detail=f"File {filename!r} is not a valid text CSV (binary content detected).")
    lowered = raw[:64].lstrip().lower()
    for signature in _SIGNATURES:
        if lowered.startswith(signature.lower()):
            raise HTTPException(
                status_code=400,
                detail=f"File {filename!r} content does not match a CSV text file.",
            )
    try:
        if is_utf16:
            raw.decode("utf-16")
        else:
            try:
                raw.decode("utf-8-sig")
            except UnicodeDecodeError:
                raw.decode("cp1252")
    except UnicodeDecodeError:
        raise HTTPException(
            status_code=400,
            detail=f"File {filename!r} is not a readable CSV text file.",
        )
    if not raw.strip():
        raise HTTPException(status_code=400, detail=f"Uploaded file {filename!r} is empty.")


def _validate_xlsx_magic(raw: bytes, filename: str) -> None:
    if not raw.startswith(_ZIP_MAGIC):
        raise HTTPException(
            status_code=400,
            detail=f"File {filename!r} is not a valid .xlsx workbook (missing ZIP signature).",
        )
    try:
        with zipfile.ZipFile(io.BytesIO(raw)) as archive:
            names = set(archive.namelist())
            if "xl/vbaProject.bin" in names or any(
                name.lower().endswith("vbaproject.bin") for name in names
            ):
                raise HTTPException(
                    status_code=400,
                    detail="Macro-enabled workbooks are not allowed (VBA project detected).",
                )
            content_types_name = "[Content_Types].xml"
            content_types = b""
            if content_types_name in names:
                content_types = archive.read(content_types_name)
            lowered_types = content_types.lower()
            if b"macroenabled" in lowered_types or b"vbaproject" in lowered_types:
                raise HTTPException(
                    status_code=400,
                    detail="Macro-enabled workbooks are not allowed (.xlsm content detected).",
                )
            if "xl/workbook.xml" not in names and "xl/workbook.bin" not in names:
                raise HTTPException(
                    status_code=400,
                    detail=f"File {filename!r} is not a valid .xlsx workbook (missing workbook part).",
                )
    except HTTPException:
        raise
    except zipfile.BadZipFile:
        raise HTTPException(
            status_code=400,
            detail=f"File {filename!r} is not a valid .xlsx workbook (corrupt ZIP).",
        )


def _validate_xls_magic(raw: bytes, filename: str) -> None:
    if not raw.startswith(OLE_MAGIC):
        raise HTTPException(
            status_code=400,
            detail=f"File {filename!r} is not a valid .xls workbook (missing OLE signature).",
        )


def prepare_upload(file: UploadFile) -> UploadPayload:
    """Validate metadata/content of an upload and return bounded raw bytes."""
    filename = sanitize_filename(file.filename)
    extension = Path(filename).suffix.lower()
    if extension not in ALLOWED_EXTENSIONS:
        _raise_unsupported(filename)

    content_type = (file.content_type or "").split(";")[0].strip().lower()
    if content_type not in ALLOWED_CONTENT_TYPES:
        raise HTTPException(
            status_code=400,
            detail=f"Unsupported content type {content_type!r} for {filename!r}.",
        )

    limit = max_upload_bytes()
    read = getattr(file, "file", None)
    if read is None:
        raw = b""
    else:
        try:
            raw = read.read(limit + 1)
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"Could not read uploaded file: {exc}")
    if len(raw) > limit:
        raise HTTPException(
            status_code=413,
            detail=(
                f"File too large. Maximum upload size is "
                f"{limit // (1024 * 1024)} MB ({limit} bytes)."
            ),
        )

    if extension == ".csv":
        _validate_csv_magic(raw, filename)
    elif extension == ".xlsx":
        _validate_xlsx_magic(raw, filename)
    else:
        _validate_xls_magic(raw, filename)

    return UploadPayload(
        raw=raw,
        filename=filename,
        extension=extension,
        content_type=content_type,
    )


def enforce_row_limit(records: Iterable[object]) -> None:
    limit = max_upload_rows()
    try:
        count = len(records)  # type: ignore[arg-type]
    except TypeError:
        count = sum(1 for _ in records)
    if count > limit:
        raise HTTPException(
            status_code=400,
            detail=(
                f"Upload contains {count} rows, exceeding the maximum of {limit} rows. "
                "Split the file into smaller batches."
            ),
        )
