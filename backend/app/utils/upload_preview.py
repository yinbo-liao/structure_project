"""Read-only upload preview validation for UX-004 (dry-run before commit).

The preview never mutates the database. The commit endpoints remain the
source of truth and re-run the same validation/upsert rules; clients are told
to fix invalid rows, then commit the file (invalid rows are skipped/recorded by
the commit response).
"""
from __future__ import annotations

import csv
import io
import math
import re
from typing import Any, Dict, List, Tuple

import pandas as pd

from app.schemas import normalize_inspection_category
from app.utils.uploads import enforce_row_limit


def _read_records(filename: str, raw: bytes) -> List[dict]:
    name = filename.lower()
    records: List[dict] = []
    if name.endswith(".csv"):
        content = raw.decode("utf-8", errors="ignore").lstrip("\ufeff")
        if (not content.strip()) or (raw[:2] in (b"\xff\xfe", b"\xfe\xff")):
            try:
                content = raw.decode("utf-16", errors="ignore").lstrip("\ufeff")
            except Exception:
                pass
        sample = content[:1024]
        try:
            dialect = csv.Sniffer().sniff(sample)
            records = list(csv.DictReader(io.StringIO(content), dialect=dialect))
        except Exception:
            delim = "\t" if "\t" in sample else ","
            records = list(csv.DictReader(io.StringIO(content), delimiter=delim))
    elif name.endswith(".xlsx"):
        try:
            records = pd.read_excel(io.BytesIO(raw), engine="openpyxl").to_dict(orient="records")
        except Exception as exc:
            raise ValueError(f"Failed to parse Excel (.xlsx): {exc}") from exc
    elif name.endswith(".xls"):
        try:
            records = pd.read_excel(io.BytesIO(raw), engine="xlrd").to_dict(orient="records")
        except Exception as exc:
            raise ValueError(f"Failed to parse Excel (.xls): {exc}") from exc
    else:
        raise ValueError("Unsupported file format. Use .csv, .xlsx, or .xls")
    return records


def _is_blank(value: Any) -> bool:
    if value is None:
        return True
    if isinstance(value, float) and math.isnan(value):
        return True
    try:
        if pd.isna(value):
            return True
    except (TypeError, ValueError):
        pass
    return str(value).strip() == ""


def _cell_text(value: Any) -> str:
    if _is_blank(value):
        return ""
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    text = str(value).strip()
    return "" if text.lower() in ("nan", "none") else text


def _error_csv(errors: List[Dict[str, Any]]) -> str:
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\r\n")
    writer.writerow(["row", "field", "message"])
    for error in errors:
        writer.writerow([error["row"], error["field"], error["message"]])
    return buffer.getvalue()


def _material_norm_key(key: str) -> str:
    s = str(key or "").strip().lower().replace(" ", "_").lstrip("\ufeff")
    synonyms = {
        "piece_mark": "piece_mark_no", "piece_mark_number": "piece_mark_no",
        "piece_no": "piece_mark_no", "pm": "piece_mark_no", "pm_no": "piece_mark_no",
        "piece": "piece_mark_no", "material": "material_type", "thk": "thickness",
        "heat_number": "heat_no", "category": "structure_category",
        "structure_categor": "structure_category", "structure_cat": "structure_category",
        "struct_category": "structure_category", "structure": "structure_category",
        "spec": "structure_spec", "specification": "structure_spec", "block": "block_no",
        "blk_no": "block_no", "blk": "block_no", "drawing": "drawing_no", "rev": "drawing_rev",
        "material_report": "material_report_no", "status": "inspection_status",
    }
    return synonyms.get(s, s)


def preview_material_register(
    db: Any, project_id: int, filename: str, raw: bytes
) -> Dict[str, Any]:
    from app.models import StructureMaterialRegister

    try:
        records = _read_records(filename, raw)
    except ValueError as exc:
        raise ValueError(str(exc)) from exc
    enforce_row_limit(records)
    allowed_categories = {"type-I", "type-II", "type-III", "Special"}
    existing = {
        row.piece_mark_no: row
        for row in db.query(StructureMaterialRegister).filter(
            StructureMaterialRegister.project_id == project_id
        ).all()
    }
    seen_in_file = set()
    errors: List[Dict[str, Any]] = []
    preview_rows: List[Dict[str, Any]] = []
    create_count = 0
    update_count = 0
    total = 0
    for index, row in enumerate(records, start=2):
        if _is_blank_all(row):
            continue
        total += 1
        nrow = {_material_norm_key(k): v for k, v in (row or {}).items() if k is not None}
        piece = _cell_text(nrow.get("piece_mark_no"))
        category = normalize_inspection_category(_cell_text(nrow.get("structure_category"))) or ""
        row_errors: List[Tuple[str, str]] = []
        if not piece:
            row_errors.append(("piece_mark_no", "piece_mark_no required"))
        elif re.sub(r"[^a-z0-9]", "", piece.lower()) in ("piecemarkno", "piecemarknumber"):
            # Repeated header row from paged/filtered exports: ignored by commit.
            total -= 1
            continue
        if category and category not in allowed_categories:
            row_errors.append((
                "structure_category",
                f'structure_category must be one of: {", ".join(sorted(allowed_categories))}',
            ))
        if row_errors:
            for field, message in row_errors:
                errors.append({"row": index, "field": field, "message": message})
            preview_rows.append({
                "row": index, "action": "invalid", "piece_mark_no": piece or None,
                "messages": [message for _, message in row_errors],
            })
            continue
        status = _cell_text(nrow.get("inspection_status")) or "pending"
        status = status.lower() if status.lower() in {"pending", "inspected", "rejected"} else "pending"
        action = "update" if piece in existing or piece in seen_in_file else "create"
        seen_in_file.add(piece)
        if action == "create":
            create_count += 1
        else:
            update_count += 1
        if len(preview_rows) < 100:
            preview_rows.append({
                "row": index, "action": action, "piece_mark_no": piece,
                "data": {
                    "piece_mark_no": piece,
                    "material_type": _cell_text(nrow.get("material_type")) or None,
                    "grade": _cell_text(nrow.get("grade")) or None,
                    "heat_no": _cell_text(nrow.get("heat_no")) or None,
                    "structure_category": category or None,
                    "inspection_status": status,
                },
                "messages": [],
            })
    invalid = total - (create_count + update_count)
    return {
        "upload_type": "material_register",
        "dry_run": True,
        "filename": filename,
        "total_rows": total,
        "valid_rows": create_count + update_count,
        "invalid_rows": invalid,
        "summary": {"create": create_count, "update": update_count, "invalid": invalid},
        "rows_preview": preview_rows,
        "errors": errors,
        "error_csv": _error_csv(errors),
        "policy": (
            "Preview is read-only. Commit re-validates every row; invalid rows are skipped "
            "and reported in the commit response. Duplicate piece marks update the existing row."
        ),
    }


def _is_blank_all(row: Any) -> bool:
    if not isinstance(row, dict):
        return True
    return all(_is_blank(v) for v in row.values())


def _master_norm_key(key: str) -> str:
    key = str(key or "").strip().lower()
    key = re.sub(r"\([^)]*\)", "", key)
    key = re.sub(r"[^a-z0-9]+", "_", key)
    return key.strip("_")


def preview_master_joint_list(
    db: Any, project_id: int, filename: str, raw: bytes
) -> Dict[str, Any]:
    from app.models import StructureMasterJointList

    records = _read_records(filename, raw)
    enforce_row_limit(records)
    syn = {
        "draw_no": ["draw_no", "drawing_no"],
        "structure_category": ["structure_category", "system_no", "structure"],
        "page_no": ["page_no", "line_no", "page"],
        "drawing_rev": ["drawing_rev", "spool_no", "revision", "rev"],
        "joint_no": ["joint_no"],
        "block_no": ["block_no", "block"],
        "thickness": ["thickness", "size"],
        "weld_type": ["weld_type"],
        "weld_length": ["weld_length", "length"],
        "part1_piece_mark_no": ["part1_piece_mark_no", "part_1_piece_mark", "part1_piece_mark"],
        "part2_piece_mark_no": ["part2_piece_mark_no", "part_2_piece_mark", "part2_piece_mark"],
        "fitup_status": ["fitup_status", "fit_up_status"],
        "final_status": ["final_status"],
        "fit_up_report_no": ["fit_up_report_no", "fitup_report_no", "fit up report no"],
        "final_report_no": ["final_report_no", "final report no"],
        "inspection_category": ["inspection_category", "category"],
    }
    columns_norm = set()
    for record in records:
        columns_norm.update(_master_norm_key(k) for k in record.keys())
    required_groups = ["draw_no", "structure_category", "page_no", "drawing_rev", "joint_no"]
    missing = [g for g in required_groups if not any(k in columns_norm for k in syn[g])]
    if missing:
        raise ValueError(f"Missing required columns: {', '.join(missing)}")

    existing = {
        (
            row.draw_no, row.structure_category, row.page_no, row.drawing_rev, row.joint_no
        )
        for row in db.query(StructureMasterJointList).filter(
            StructureMasterJointList.project_id == project_id
        ).all()
    }
    seen_in_file = set()
    errors: List[Dict[str, Any]] = []
    preview_rows: List[Dict[str, Any]] = []
    create_count = update_count = total = 0
    for index, row in enumerate(records, start=2):
        if _is_blank_all(row):
            continue
        total += 1
        nrow = {_master_norm_key(k): v for k, v in (row or {}).items() if k is not None}

        def get_val(keys):
            for key in keys:
                if key in nrow and not _is_blank(nrow[key]):
                    return nrow[key]
            return None

        data = {
            key: _cell_text(get_val(syn[key])) or None
            for key in ("draw_no", "structure_category", "page_no", "drawing_rev", "joint_no")
        }
        row_errors = []
        for field in ("draw_no", "structure_category", "page_no", "drawing_rev", "joint_no"):
            if not data[field]:
                row_errors.append((field, f"Required field missing: {field}"))
        if row_errors:
            for field, message in row_errors:
                errors.append({"row": index, "field": field, "message": message})
            preview_rows.append({
                "row": index, "action": "invalid",
                "joint_no": data.get("joint_no"), "messages": [m for _, m in row_errors],
            })
            continue
        key = (
            data["draw_no"], data["structure_category"], data["page_no"],
            data["drawing_rev"], data["joint_no"],
        )
        action = "update" if key in existing or key in seen_in_file else "create"
        seen_in_file.add(key)
        if action == "create":
            create_count += 1
        else:
            update_count += 1
        if len(preview_rows) < 100:
            preview_rows.append({
                "row": index, "action": action, "joint_no": data["joint_no"],
                "data": data, "messages": [],
            })
    invalid = total - (create_count + update_count)
    return {
        "upload_type": "master_joint_list",
        "dry_run": True,
        "filename": filename,
        "total_rows": total,
        "valid_rows": create_count + update_count,
        "invalid_rows": invalid,
        "summary": {"create": create_count, "update": update_count, "invalid": invalid},
        "rows_preview": preview_rows,
        "errors": errors,
        "error_csv": _error_csv(errors),
        "policy": (
            "Preview is read-only. Commit re-validates every row; invalid rows are skipped "
            "and reported in the commit response. Existing joints are updated by natural key."
        ),
    }
