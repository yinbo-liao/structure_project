from fastapi import APIRouter, Depends, Header, HTTPException, status, Query, UploadFile, File, Body, Response
from fastapi.responses import PlainTextResponse, StreamingResponse
from sqlalchemy.orm import Session
from sqlalchemy import and_, or_, func
from sqlalchemy.exc import IntegrityError
from typing import Optional, List
import re
import math
import csv
import io
import logging
import os
import json
import hashlib
import pandas as pd
from datetime import datetime, timedelta
from app.database import get_db, SessionLocal
from app.idempotency import idempotent_route

from app.utils.ndt_report_validator import validate_ndt_report_number, is_valid_ndt_report_number, suggest_correction
from app.utils.uploads import prepare_upload, enforce_row_limit
from app.utils.pagination import paginate_query

from app.models import (
    StructureMasterJointList, StructureMaterialRegister,
    StructureFitUpInspection, StructureFinalInspection, StructureNDTRequest,
    NDTTest, StructureNDTStatusRecord, WPSRegister, WelderRegister, NDTRequirement,
    User as UserModel, Project as ProjectModel, NDTTypes, AuditLog
)
from app.schemas import (
    StructureMasterJoint as StructureMasterJointSchema, StructureMasterJointCreate,
    StructureMaterialRegister as StructureMaterialRegisterSchema, StructureMaterialRegisterCreate,
    StructureFitUpInspection as StructureFitUpInspectionSchema, StructureFitUpInspectionCreate,
    StructureFinalInspection as StructureFinalInspectionSchema, StructureFinalInspectionCreate,
    StructureNDTRequest as StructureNDTRequestSchema, StructureNDTRequestCreate,
    NDTTest as NDTTestSchema, NDTTestCreate, StructureNDTStatusRecord as StructureNDTStatusRecordSchema,
    normalize_inspection_category
)
from app.auth import (
    ensure_project_access,
    get_current_user,
    get_user_project_ids,
    require_editor,
    require_admin,
    user_can_access_project,
)
from sqlalchemy.orm import joinedload
from app.services.ndt_sync_service import NDTSyncService

logger = logging.getLogger(__name__)

router = APIRouter()

# Durable, hash-chained audit logging (SEC-006)
_AUDIT_SENSITIVE_KEY_MARKERS = (
    "password", "passwd", "secret", "token", "authorization", "cookie",
    "csrf", "api_key", "apikey", "hash", "session", "credential",
    "private_key", "access_key",
)
_AUDIT_MAX_STRING = 500
_AUDIT_MAX_DEPTH = 6


def _audit_snapshot(obj):
    try:
        return {c.name: getattr(obj, c.name) for c in obj.__table__.columns}
    except Exception:
        return {}


def _audit_redact(value, depth: int = 0):
    """Recursively drop sensitive keys and cap size/depth for audit details."""
    if depth > _AUDIT_MAX_DEPTH:
        return "[truncated]"
    if isinstance(value, dict):
        result = {}
        for key, item in value.items():
            key_text = str(key)
            lowered = key_text.lower()
            if any(marker in lowered for marker in _AUDIT_SENSITIVE_KEY_MARKERS):
                result[key_text] = "[redacted]"
            else:
                result[key_text] = _audit_redact(item, depth + 1)
        return result
    if isinstance(value, (list, tuple, set)):
        return [_audit_redact(item, depth + 1) for item in list(value)[:200]]
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, str):
        return value if len(value) <= _AUDIT_MAX_STRING else value[:_AUDIT_MAX_STRING] + "[truncated]"
    if hasattr(value, "__table__"):
        return "[object]"
    return value


def compute_audit_hash(
    prev_hash: Optional[str],
    timestamp,
    actor: Optional[str],
    action: str,
    entity: str,
    record_id: Optional[int],
    project_id: Optional[int],
    details: dict,
) -> str:
    """Canonical SHA-256 chain hash over previous hash + audit fields."""
    ts_text = timestamp.isoformat() if isinstance(timestamp, datetime) else str(timestamp)
    canonical_details = json.dumps(
        details or {}, sort_keys=True, separators=(",", ":"), ensure_ascii=True, default=str
    )
    payload = "\n".join(
        [
            prev_hash or ("0" * 64),
            ts_text,
            actor or "",
            action or "",
            entity or "",
            "" if record_id is None else str(record_id),
            "" if project_id is None else str(project_id),
            canonical_details,
        ]
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _audit_write_db(
    db: Session,
    *,
    entity: str,
    action: str,
    actor: Optional[str],
    details: Optional[dict] = None,
    record_id: Optional[int] = None,
    project_id: Optional[int] = None,
    timestamp: Optional[datetime] = None,
):
    ts = timestamp or datetime.utcnow()
    if isinstance(ts, str):
        try:
            ts = datetime.fromisoformat(ts.replace("Z", "+00:00")).replace(tzinfo=None)
        except ValueError:
            ts = datetime.utcnow()
    last = db.query(AuditLog).order_by(AuditLog.id.desc()).first()
    prev_hash = last.entry_hash if last is not None else ("0" * 64)
    entry_hash = compute_audit_hash(
        prev_hash, ts, actor, action, entity, record_id, project_id, details or {}
    )
    row = AuditLog(
        timestamp=ts,
        actor=actor,
        action=action,
        entity=entity,
        record_id=record_id,
        project_id=project_id,
        details=details or {},
        prev_hash=prev_hash,
        entry_hash=entry_hash,
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


def _audit_write(kind: str, entry: dict, db: Optional[Session] = None):
    owns_session = db is None
    session = db
    try:
        if session is None:
            session = SessionLocal()
        return _audit_write_db(
            session,
            entity=kind,
            action=entry.get("action") or "unknown",
            actor=entry.get("user"),
            details={
                "before": _audit_redact(entry.get("before")),
                "after": _audit_redact(entry.get("after")),
            },
            record_id=entry.get("id"),
            project_id=entry.get("project_id"),
            timestamp=entry.get("ts"),
        )
    finally:
        if owns_session and session is not None:
            session.close()


def _audit(
    kind: str,
    action: str,
    user,
    before=None,
    after=None,
    record_id: Optional[int] = None,
    project_id: Optional[int] = None,
    db: Optional[Session] = None,
):
    try:
        entry = {
            "ts": datetime.utcnow(),
            "entity": kind,
            "action": action,
            "id": record_id,
            "project_id": project_id,
            "user": getattr(user, "email", None) or "system",
            "before": before,
            "after": after,
        }
        _audit_write(kind, entry, db=db)
    except Exception:
        logger.warning("Audit log write failed for %s/%s", kind, action, exc_info=True)

def _trigger_ndt_sync_by_final_id(db: Session, final_id: int):
    """
    Trigger NDT sync for a specific joint via final inspection ID.
    Finds the master joint associated with the final inspection and syncs NDT data.
    """
    try:
        final = db.query(StructureFinalInspection).filter(StructureFinalInspection.id == final_id).first()
        if not final:
            return
        
        fitup = None
        if final.fitup_id:
            fitup = db.query(StructureFitUpInspection).filter(StructureFitUpInspection.id == final.fitup_id).first()
        
        target_joint = None
        if fitup and fitup.master_joint_id:
             target_joint = db.query(StructureMasterJointList).filter(StructureMasterJointList.id == fitup.master_joint_id).first()

        if not target_joint:
            # Fallback: try to find master joint by fields
            draw_no = getattr(final, 'draw_no', None) or (fitup.draw_no if fitup else None)
            structure_category = getattr(final, 'structure_category', None) or (fitup.structure_category if fitup else None)
            page_no = getattr(final, 'page_no', None) or (fitup.page_no if fitup else None)
            drawing_rev = getattr(final, 'drawing_rev', None) or (fitup.drawing_rev if fitup else None)
            joint_no = final.joint_no
            
            if not joint_no:
                 return

            query = db.query(StructureMasterJointList).filter(
                StructureMasterJointList.project_id == final.project_id,
                StructureMasterJointList.joint_no == joint_no
            )
            
            if draw_no:
                query = query.filter(StructureMasterJointList.draw_no == draw_no)
            if structure_category:
                query = query.filter(StructureMasterJointList.structure_category == structure_category)
            if page_no:
                query = query.filter(StructureMasterJointList.page_no == page_no)
            if drawing_rev:
                 query = query.filter(StructureMasterJointList.drawing_rev == drawing_rev)
                 
            target_joint = query.first()
            
            # If strict match failed, try lenient match on joint_no only if unique
            if not target_joint:
                 candidates = db.query(StructureMasterJointList).filter(
                    StructureMasterJointList.project_id == final.project_id,
                    StructureMasterJointList.joint_no == joint_no
                 ).all()
                 if len(candidates) == 1:
                     target_joint = candidates[0]
                     logging.info(f"Found unique master joint match by joint_no only: {target_joint.id}")

        if target_joint:
            service = NDTSyncService(db)
            logging.info(f"Triggering sync for master joint ID: {target_joint.id}")
            service.sync_joint_ndt_data(target_joint.id)
        else:
            logging.warning(f"Could not find master joint for Final {final.id}")

    except Exception as e:
        logging.error(f"Error triggering NDT sync: {e}")

# Audit log endpoints (admin-only, DB-backed with pagination)
def _audit_row_payload(row: AuditLog) -> dict:
    details = row.details if isinstance(row.details, dict) else {}
    return {
        "id": row.id,
        "timestamp": row.timestamp.isoformat() if row.timestamp else None,
        "actor": row.actor,
        "action": row.action,
        "entity": row.entity,
        "record_id": row.record_id,
        "project_id": row.project_id,
        "details": details,
        "prev_hash": row.prev_hash,
        "entry_hash": row.entry_hash,
    }


@router.get("/audit-logs/dates")
def list_audit_log_dates(
    db: Session = Depends(get_db),
    current_user: UserModel = Depends(require_admin),
):
    rows = db.query(func.date(AuditLog.timestamp)).distinct().all()
    return sorted(str(row[0]) for row in rows if row[0] is not None)


@router.get("/audit-logs")
def list_audit_logs(
    date: Optional[str] = Query(None, description="Filter YYYY-MM-DD"),
    project_id: Optional[int] = Query(None),
    skip: int = Query(0, ge=0),
    limit: int = Query(100, ge=1, le=500),
    db: Session = Depends(get_db),
    current_user: UserModel = Depends(require_admin),
):
    query = db.query(AuditLog)
    if date is not None:
        if not re.match(r"^\d{4}-\d{2}-\d{2}$", date):
            raise HTTPException(status_code=400, detail="Invalid date format")
        start = datetime.strptime(date, "%Y-%m-%d")
        query = query.filter(AuditLog.timestamp >= start, AuditLog.timestamp < start + timedelta(days=1))
    if project_id is not None:
        query = query.filter(AuditLog.project_id == project_id)
    total = query.count()
    rows = (
        query.order_by(AuditLog.timestamp.desc(), AuditLog.id.desc())
        .offset(skip)
        .limit(limit)
        .all()
    )
    return {
        "items": [_audit_row_payload(row) for row in rows],
        "total": total,
        "skip": skip,
        "limit": limit,
    }


@router.get("/audit-logs/{date}")
def get_audit_log_by_date(
    date: str,
    skip: int = Query(0, ge=0),
    limit: int = Query(500, ge=1, le=1000),
    db: Session = Depends(get_db),
    current_user: UserModel = Depends(require_admin),
):
    # rudimentary validation YYYY-MM-DD
    if not re.match(r"^\d{4}-\d{2}-\d{2}$", date):
        raise HTTPException(status_code=400, detail="Invalid date format")
    start = datetime.strptime(date, "%Y-%m-%d")
    query = db.query(AuditLog).filter(
        AuditLog.timestamp >= start, AuditLog.timestamp < start + timedelta(days=1)
    )
    total = query.count()
    rows = (
        query.order_by(AuditLog.timestamp, AuditLog.id)
        .offset(skip)
        .limit(limit)
        .all()
    )
    lines = []
    for row in rows:
        payload = _audit_row_payload(row)
        details = payload.get("details") or {}
        lines.append(
            f"{payload['timestamp']} [{row.entity}] {row.action} "
            f"id={row.record_id} project_id={row.project_id} user={row.actor} "
            f"details={json.dumps(details, default=str, sort_keys=True)}\n"
        )
    return PlainTextResponse(
        "".join(lines),
        status_code=200,
        headers={"X-Total-Count": str(total)},
    )

# Structure Master Joint List Routes
@router.get("/structure/master-joint-list", response_model=List[StructureMasterJointSchema])
def get_structure_master_joint_list(
    response: Response,
    skip: int = 0,
    limit: int = Query(1000, ge=1, le=5000),
    sort: Optional[str] = Query(None, description="Comma-separated sort fields; prefix with - for descending"),
    project_id: Optional[int] = Query(None),
    structure_category: Optional[str] = Query(None),
    page_no: Optional[str] = Query(None),
    block_no: Optional[str] = Query(None),
    joint_no: Optional[str] = Query(None),
    block_no_contains: Optional[str] = Query(None),
    draw_no_contains: Optional[str] = Query(None),
    joint_no_contains: Optional[str] = Query(None),
    inspection_category_contains: Optional[str] = Query(None),
    fit_up_report_no_contains: Optional[str] = Query(None),
    final_report_no_contains: Optional[str] = Query(None),
    exclude_with_fitup: bool = Query(False, description="Exclude joints that already have fit-up records"),
    db: Session = Depends(get_db),
    current_user: UserModel = Depends(get_current_user)
):
    query = db.query(StructureMasterJointList)
    
    # Filter by project access
    if project_id:
        project = db.query(ProjectModel).filter(ProjectModel.id == project_id).first()
        if not project:
            raise HTTPException(status_code=404, detail="Project not found")
        ensure_project_access(db, current_user, project.id)
        query = query.filter(StructureMasterJointList.project_id == project_id)
    else:
        # Only show master joints for projects user has access to
        if current_user.role != 'admin':
            user_project_ids = get_user_project_ids(db, current_user)
            query = query.filter(StructureMasterJointList.project_id.in_(user_project_ids))
    
    # Additional filters
    if structure_category:
        query = query.filter(StructureMasterJointList.structure_category == structure_category)
    if page_no:
        query = query.filter(StructureMasterJointList.page_no.contains(page_no))
    if block_no:
        query = query.filter(StructureMasterJointList.block_no == block_no)
    if joint_no:
        query = query.filter(StructureMasterJointList.joint_no == joint_no)
    for field_name, value in (
        ("block_no", block_no_contains),
        ("draw_no", draw_no_contains),
        ("joint_no", joint_no_contains),
        ("inspection_category", inspection_category_contains),
        ("fit_up_report_no", fit_up_report_no_contains),
        ("final_report_no", final_report_no_contains),
    ):
        if value:
            column = getattr(StructureMasterJointList, field_name)
            query = query.filter(column.ilike(f"%{value}%"))
    
    # Exclude joints that already have fit-up records.
    # A correlated NOT EXISTS keeps this to a single SQL statement regardless
    # of how many fit-up rows exist (the old OR-per-tuple form could exceed
    # SQLite's parameter limit and produced huge SQL for thousands of joints).
    if exclude_with_fitup and project_id is not None:
        from sqlalchemy import and_, exists

        query = query.filter(
            ~exists().where(
                and_(
                    StructureFitUpInspection.project_id == project_id,
                    StructureFitUpInspection.draw_no == StructureMasterJointList.draw_no,
                    StructureFitUpInspection.structure_category == StructureMasterJointList.structure_category,
                    StructureFitUpInspection.page_no == StructureMasterJointList.page_no,
                    StructureFitUpInspection.drawing_rev == StructureMasterJointList.drawing_rev,
                    StructureFitUpInspection.joint_no == StructureMasterJointList.joint_no,
                )
            )
        )
    
    return paginate_query(
        query,
        response=response,
        skip=skip,
        limit=limit,
        sort=sort,
        sortable={name: getattr(StructureMasterJointList, name) for name in (
            "id", "draw_no", "joint_no", "structure_category", "page_no", "block_no",
        )},
    )

@router.post("/structure/master-joint-list", response_model=StructureMasterJointSchema)
def create_structure_master_joint(
    master_joint: StructureMasterJointCreate,
    db: Session = Depends(get_db),
    current_user: UserModel = Depends(require_editor)
):
    # Verify project access
    project = db.query(ProjectModel).filter(ProjectModel.id == master_joint.project_id).first()
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")
    ensure_project_access(db, current_user, master_joint.project_id)

    data = master_joint.model_dump()
    # Remove fields that are in schema but not in model
    if 'weld_site' in data:
        del data['weld_site']
        
    db_master_joint = StructureMasterJointList(**data)
    db.add(db_master_joint)
    db.commit()
    db.refresh(db_master_joint)
    return db_master_joint

@router.put("/structure/master-joint-list/{joint_id}", response_model=StructureMasterJointSchema)
def update_structure_master_joint(
    joint_id: int,
    joint_update: dict,
    db: Session = Depends(get_db),
    current_user: UserModel = Depends(require_editor)
):
    joint = db.query(StructureMasterJointList).filter(StructureMasterJointList.id == joint_id).first()
    if not joint:
        raise HTTPException(status_code=404, detail="Structure master joint not found")
    project = db.query(ProjectModel).filter(ProjectModel.id == joint.project_id).first()
    ensure_project_access(db, current_user, project.id)

    update_data = dict(joint_update) if isinstance(joint_update, dict) else joint_update.model_dump(exclude_unset=True)
    from app.utils.optimistic import conflict_detail, extract_expected_version, timestamps_equal

    expected_version = extract_expected_version(update_data)
    if expected_version is not None and not timestamps_equal(expected_version, joint.updated_at):
        raise HTTPException(
            status_code=409,
            detail=conflict_detail(
                "This record was modified by someone else. Reload the latest record and try again.",
                joint,
                StructureMasterJointSchema,
            ),
        )
    immutable = {"id", "project_id", "created_at", "updated_at", "expected_updated_at"}
    update_data.pop("expected_updated_at", None)
    update_data.pop("updated_at", None)
    for k, v in update_data.items():
        if k in immutable:
            continue
        if k == 'inspection_category':
            v = normalize_inspection_category(v)
        setattr(joint, k, v)
    # Explicit microsecond timestamp so optimistic conflict detection works even
    # on SQLite where CURRENT_TIMESTAMP has one-second resolution.
    joint.updated_at = datetime.utcnow()
    db.commit()
    db.refresh(joint)
    return joint

@router.delete("/structure/master-joint-list/{joint_id}")
def delete_structure_master_joint(
    joint_id: int,
    db: Session = Depends(get_db),
    current_user: UserModel = Depends(require_admin)
):
    joint = db.query(StructureMasterJointList).filter(StructureMasterJointList.id == joint_id).first()
    if not joint:
        raise HTTPException(status_code=404, detail="Structure master joint not found")
    project = db.query(ProjectModel).filter(ProjectModel.id == joint.project_id).first()
    ensure_project_access(db, current_user, project.id)
    db.delete(joint)
    db.commit()
    return {"message": "Structure master joint deleted successfully"}

@router.post("/structure/master-joint-list/upload")
@idempotent_route("/api/v1/structure/master-joint-list/upload")
def upload_structure_master_joint_list(
    project_id: int = Query(...),
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    current_user: UserModel = Depends(require_editor),
    idempotency_key: Optional[str] = Header(default=None, alias="Idempotency-Key"),
):
    # Verify project access
    project = db.query(ProjectModel).filter(ProjectModel.id == project_id).first()
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")
    ensure_project_access(db, current_user, project_id)

    payload = prepare_upload(file)
    raw = payload.raw
    name = payload.filename.lower()

    try:
        def decode_csv(data: bytes) -> str:
            for encoding in ('utf-8-sig', 'utf-16', 'cp1252'):
                try:
                    return data.decode(encoding)
                except UnicodeDecodeError:
                    continue
            return data.decode('utf-8', errors='replace')

        def norm_key(k: str) -> str:
            """Normalize a header cell: case, punctuation, units and spacing."""
            key = str(k or '').strip().lower()
            key = re.sub(r'\([^)]*\)', '', key)  # drop units such as "(mm)"
            key = re.sub(r'[^a-z0-9]+', '_', key)
            return key.strip('_')

        def is_blank(value) -> bool:
            if value is None:
                return True
            if isinstance(value, float) and math.isnan(value):
                return True
            try:
                if pd.isna(value):
                    return True
            except (TypeError, ValueError):
                pass
            return str(value).strip() == ''

        def cell_text(value):
            if is_blank(value):
                return None
            if isinstance(value, float) and value.is_integer():
                value = int(value)
            return str(value).strip() or None

        def cell_float(value):
            if is_blank(value):
                return None
            if isinstance(value, (int, float)):
                return float(value)
            text = str(value).strip().replace(',', '.')
            text = re.sub(r'[^0-9.\-]', '', text)
            return float(text) if text not in ('', '-', '.') else None

        records: List[dict] = []
        if name.endswith('.csv'):
            content = decode_csv(raw)
            sample = content[:2048]
            first_line = content.splitlines()[0] if content.splitlines() else ''
            if (
                not any(sep in first_line for sep in (',', '\t', ';'))
                and re.search(r'\s{2,}', first_line)
            ):
                # Space-aligned columns (e.g. pasted from Excel): split on 2+ spaces.
                content = re.sub(r'[ \u00a0]{2,}', '\t', content)
                delimiter = '\t'
            else:
                try:
                    delimiter = csv.Sniffer().sniff(sample).delimiter
                except Exception:
                    delimiter = '\t' if '\t' in sample else ','
            records = list(csv.DictReader(io.StringIO(content), delimiter=delimiter))
        else:
            engine = 'openpyxl' if payload.extension == '.xlsx' else 'xlrd'
            try:
                df = pd.read_excel(io.BytesIO(raw), engine=engine)
            except ImportError:
                raise HTTPException(status_code=400, detail=f"Excel parsing requires '{engine}' for {payload.extension}")
            except Exception as exc:
                raise HTTPException(status_code=400, detail=f"Failed to parse Excel ({payload.extension}): {exc}")
            records = df.to_dict(orient='records')
        enforce_row_limit(records)

        syn = {
            'draw_no': ['draw_no', 'drawing_no'],
            'structure_category': ['structure_category', 'system_no', 'structure'],
            'page_no': ['page_no', 'line_no', 'page'],
            'drawing_rev': ['drawing_rev', 'spool_no', 'revision', 'rev'],
            'joint_no': ['joint_no'],
            'block_no': ['block_no', 'block'],
            'thickness': ['thickness', 'size'],
            'weld_type': ['weld_type'],
            'weld_length': ['weld_length', 'length'],
            'part1_piece_mark_no': ['part1_piece_mark_no', 'part_1_piece_mark', 'part1_piece_mark'],
            'part2_piece_mark_no': ['part2_piece_mark_no', 'part_2_piece_mark', 'part2_piece_mark'],
            'fitup_status': ['fitup_status', 'fit_up_status'],
            'final_status': ['final_status'],
            'fit_up_report_no': ['fit_up_report_no', 'fitup_report_no', 'fit up report no'],
            'final_report_no': ['final_report_no', 'final report no'],
            'inspection_category': ['inspection_category', 'category']
        }

        def get_val(nrow: dict, keys: List[str]):
            for k in keys:
                if k in nrow and not is_blank(nrow[k]):
                    return nrow[k]
            return None

        columns_norm = set()
        for r in records:
            columns_norm.update(norm_key(k) for k in r.keys())
        required_groups = ['draw_no', 'structure_category', 'page_no', 'drawing_rev', 'joint_no']
        missing = [g for g in required_groups if not any(k in columns_norm for k in syn[g])]
        if missing:
            accepted = '; '.join(f"{g} (e.g. '{syn[g][0]}')" for g in missing)
            raise HTTPException(
                status_code=400,
                detail=f"Missing required columns: {', '.join(missing)}. Accepted headers: {accepted}",
            )

        created_count = 0
        errors: List[str] = []
        for index, row in enumerate(records, start=2):
            try:
                if all(is_blank(value) for value in row.values()):
                    continue
                nrow = {norm_key(k): v for k, v in row.items() if k is not None}
                master_joint_data = {
                    'project_id': project_id,
                    'draw_no': cell_text(get_val(nrow, syn['draw_no'])) or '',
                    'structure_category': cell_text(get_val(nrow, syn['structure_category'])) or '',
                    'page_no': cell_text(get_val(nrow, syn['page_no'])) or '',
                    'drawing_rev': cell_text(get_val(nrow, syn['drawing_rev'])) or '',
                    'joint_no': cell_text(get_val(nrow, syn['joint_no'])) or '',
                    'block_no': cell_text(get_val(nrow, syn['block_no'])),
                    'thickness': cell_text(get_val(nrow, syn['thickness'])),
                    'weld_type': cell_text(get_val(nrow, syn['weld_type'])),
                    'weld_length': cell_float(get_val(nrow, syn['weld_length'])),
                    'part1_piece_mark_no': cell_text(get_val(nrow, syn['part1_piece_mark_no'])),
                    'part2_piece_mark_no': cell_text(get_val(nrow, syn['part2_piece_mark_no'])),
                    'fit_up_report_no': cell_text(get_val(nrow, syn['fit_up_report_no'])),
                    'final_report_no': cell_text(get_val(nrow, syn['final_report_no'])),
                    'fitup_status': cell_text(get_val(nrow, syn['fitup_status'])) or 'pending',
                    'final_status': cell_text(get_val(nrow, syn['final_status'])) or 'pending',
                    'inspection_category': normalize_inspection_category(
                        cell_text(get_val(nrow, syn['inspection_category']))
                    ) or 'type-I'
                }
                missing_fields = [
                    field for field in ('draw_no', 'structure_category', 'page_no', 'drawing_rev', 'joint_no')
                    if not master_joint_data[field]
                ]
                if missing_fields:
                    raise ValueError(f"Required fields missing: {', '.join(missing_fields)}")
                existing_joint = db.query(StructureMasterJointList).filter(
                    StructureMasterJointList.project_id == project_id,
                    StructureMasterJointList.draw_no == master_joint_data['draw_no'],
                    StructureMasterJointList.structure_category == master_joint_data['structure_category'],
                    StructureMasterJointList.page_no == master_joint_data['page_no'],
                    StructureMasterJointList.drawing_rev == master_joint_data['drawing_rev'],
                    StructureMasterJointList.joint_no == master_joint_data['joint_no']
                ).first()
                if existing_joint:
                    for key, value in master_joint_data.items():
                        if key != 'project_id':
                            setattr(existing_joint, key, value)
                else:
                    db.add(StructureMasterJointList(**master_joint_data))
                created_count += 1
            except Exception as e:
                errors.append(f"Row {index}: {str(e)}")
        db.commit()
        return {"message": f"Successfully processed {created_count} structure joints", "created_count": created_count, "errors": errors or None}

    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"Error processing file: {str(e) or type(e).__name__}")

@router.post("/structure/master-joint-list/upload/preview")
def preview_structure_master_joint_list_upload(
    project_id: int = Query(...),
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    current_user: UserModel = Depends(require_editor),
):
    """Dry-run master joint CSV/XLSX validation; no database writes (UX-004)."""
    project = db.query(ProjectModel).filter(ProjectModel.id == project_id).first()
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")
    ensure_project_access(db, current_user, project_id)
    payload = prepare_upload(file)
    from app.utils.upload_preview import preview_master_joint_list

    try:
        return preview_master_joint_list(db, project_id, payload.filename, payload.raw)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Preview failed: {exc}")

# Structure Material Register Routes
@router.get("/structure/material-register", response_model=List[StructureMaterialRegisterSchema])
def get_structure_material_register(
    response: Response,
    skip: int = 0,
    limit: int = Query(1000, ge=1, le=5000, description="Number of records to return (1-5000)"),
    sort: Optional[str] = Query(None, description="Comma-separated sort fields; prefix with - for descending"),
    project_id: Optional[int] = Query(None),
    piece_mark_no: Optional[str] = Query(None),
    material_type: Optional[str] = Query(None),
    heat_no: Optional[str] = Query(None),
    inspection_status: Optional[str] = Query(None),
    db: Session = Depends(get_db),
    current_user: UserModel = Depends(get_current_user)
):
    query = db.query(StructureMaterialRegister)
    
    if project_id:
        project = db.query(ProjectModel).filter(ProjectModel.id == project_id).first()
        if not project:
            raise HTTPException(status_code=404, detail="Project not found")
        ensure_project_access(db, current_user, project.id)
        query = query.filter(StructureMaterialRegister.project_id == project_id)
    else:
        if current_user.role != 'admin':
            user_project_ids = get_user_project_ids(db, current_user)
            query = query.filter(StructureMaterialRegister.project_id.in_(user_project_ids))

    if piece_mark_no:
        query = query.filter(StructureMaterialRegister.piece_mark_no.ilike(f"%{piece_mark_no}%"))
    if material_type:
        query = query.filter(StructureMaterialRegister.material_type.ilike(f"%{material_type}%"))
    if heat_no:
        query = query.filter(StructureMaterialRegister.heat_no.ilike(f"%{heat_no}%"))
    if inspection_status:
        status_value = inspection_status.strip().lower()
        if status_value == "accepted":
            query = query.filter(
                or_(
                    StructureMaterialRegister.inspection_status.ilike("accepted"),
                    StructureMaterialRegister.inspection_status.ilike("inspected"),
                )
            )
        else:
            query = query.filter(StructureMaterialRegister.inspection_status.ilike(status_value))

    return paginate_query(
        query,
        response=response,
        skip=skip,
        limit=limit,
        sort=sort,
        sortable={name: getattr(StructureMaterialRegister, name) for name in (
            "id", "piece_mark_no", "material_type", "grade", "heat_no",
            "inspection_status", "created_at", "updated_at",
        )},
    )

@router.post("/structure/material-register", response_model=StructureMaterialRegisterSchema)
def create_structure_material_register(
    material: StructureMaterialRegisterCreate,
    db: Session = Depends(get_db),
    current_user: UserModel = Depends(require_editor)
):
    project = db.query(ProjectModel).filter(ProjectModel.id == material.project_id).first()
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")
    ensure_project_access(db, current_user, material.project_id)

    # Validate structure category if provided (accept "Type-I", "TYPE I", "type 1", ...)
    allowed_structure_categories = ['type-I', 'type-II', 'type-III', 'Special']
    normalized_category = normalize_inspection_category(material.structure_category)
    if normalized_category and normalized_category not in allowed_structure_categories:
        raise HTTPException(
            status_code=400,
            detail=f'structure_category must be one of: {", ".join(allowed_structure_categories)}'
        )
    
    # Check for duplicate piece mark number in the same project
    existing_material = db.query(StructureMaterialRegister).filter(
        StructureMaterialRegister.project_id == material.project_id,
        StructureMaterialRegister.piece_mark_no == material.piece_mark_no
    ).first()
    
    if existing_material:
        raise HTTPException(
            status_code=400,
            detail=f"Material with piece mark number '{material.piece_mark_no}' already exists in this project"
        )
    
    try:
        data = material.model_dump()
        data['structure_category'] = normalized_category
        db_material = StructureMaterialRegister(**data)
        db.add(db_material)
        db.commit()
        db.refresh(db_material)
        return db_material
    except Exception as e:
        db.rollback()
        # Check if it's a unique constraint violation
        error_str = str(e).lower()
        if "unique" in error_str or "duplicate" in error_str:
            raise HTTPException(
                status_code=400,
                detail=f"Material with piece mark number '{material.piece_mark_no}' already exists in this project"
            )
        else:
            # Log the actual error for debugging
            logging.error(f"Database error creating material register: {str(e)}")
            raise HTTPException(
                status_code=500,
                detail="Database error occurred while creating material record"
            )

@router.post("/structure/material-register/upload")
@idempotent_route("/api/v1/structure/material-register/upload")
def upload_structure_material_register(
    project_id: int = Query(...),
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    current_user: UserModel = Depends(require_editor),
    idempotency_key: Optional[str] = Header(default=None, alias="Idempotency-Key"),
):
    project = db.query(ProjectModel).filter(ProjectModel.id == project_id).first()
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")
    ensure_project_access(db, current_user, project.id)
    
    payload = prepare_upload(file)
    raw = payload.raw
    records: List[dict] = []
    name = payload.filename.lower()
    if name.endswith('.csv'):
        content = raw.decode('utf-8', errors='ignore').lstrip('\ufeff')
        if (not content.strip()) or (raw[:2] in (b'\xff\xfe', b'\xfe\xff')):
            try:
                content = raw.decode('utf-16', errors='ignore').lstrip('\ufeff')
            except Exception:
                pass
        sample = content[:1024]
        try:
            dialect = csv.Sniffer().sniff(sample)
            csv_reader = csv.DictReader(io.StringIO(content), dialect=dialect)
            records = list(csv_reader)
        except Exception:
            try:
                delim = '\t' if '\t' in sample else ','
                csv_reader = csv.DictReader(io.StringIO(content), delimiter=delim)
                records = list(csv_reader)
            except Exception:
                try:
                    enc = 'utf-16' if raw[:2] in (b'\xff\xfe', b'\xfe\xff') else 'utf-8'
                    df = pd.read_csv(io.BytesIO(raw), engine='python', encoding=enc)
                    records = df.to_dict(orient='records')
                except Exception as e:
                    raise HTTPException(status_code=400, detail=f"Failed to parse CSV: {str(e)}")
    elif name.endswith('.xlsx'):
        try:
            df = pd.read_excel(io.BytesIO(raw), engine='openpyxl')
        except ImportError:
            raise HTTPException(status_code=400, detail="Excel parsing requires 'openpyxl' for .xlsx")
        except Exception as e:
            raise HTTPException(status_code=400, detail=f"Failed to parse Excel (.xlsx): {str(e)}")
        records = df.to_dict(orient='records')
    elif name.endswith('.xls'):
        try:
            df = pd.read_excel(io.BytesIO(raw), engine='xlrd')
        except ImportError:
            raise HTTPException(status_code=400, detail="Excel parsing requires 'xlrd' for .xls")
        except Exception as e:
            raise HTTPException(status_code=400, detail=f"Failed to parse Excel (.xls): {str(e)}")
        records = df.to_dict(orient='records')
    else:
        raise HTTPException(status_code=400, detail="Unsupported file format. Use .csv, .xlsx, or .xls")
    enforce_row_limit(records)

    def _norm_key(k: str) -> str:
        s = str(k or '').strip().lower().replace(' ', '_').lstrip('\ufeff')
        synonyms = {
            'piece_mark': 'piece_mark_no',
            'piece_mark_no': 'piece_mark_no',
            'piece_mark_number': 'piece_mark_no',
            'piece_no': 'piece_mark_no',
            'pm': 'piece_mark_no',
            'pm_no': 'piece_mark_no',
            'piece': 'piece_mark_no',
            'material_type': 'material_type',
            'material': 'material_type',
            'grade': 'grade',
            'thickness': 'thickness',
            'thk': 'thickness',
            'heat_no': 'heat_no',
            'heat_number': 'heat_no',
            'category': 'structure_category',
            'structure_category': 'structure_category',
            'structure_categor': 'structure_category',  # Added for "Structure Categor" spelling
            'structure_cat': 'structure_category',
            'struct_category': 'structure_category',
            'structure': 'structure_category',
            'structure_spec': 'structure_spec',
            'spec': 'structure_spec',
            'specification': 'structure_spec',
            'block_no': 'block_no',
            'block': 'block_no',
            'blk_no': 'block_no',
            'blk': 'block_no',
            'drawing_no': 'drawing_no',
            'drawing': 'drawing_no',
            'drawing_rev': 'drawing_rev',
            'rev': 'drawing_rev',
            'material_report_no': 'material_report_no',
            'material_report': 'material_report_no',
            'inspection_status': 'inspection_status',
            'status': 'inspection_status',
        }
        return synonyms.get(s, s)

    def _cell_text(value) -> str:
        """Normalize a CSV/Excel cell to a trimmed string; blanks become ''."""
        if value is None:
            return ''
        if isinstance(value, float) and math.isnan(value):
            return ''
        text = str(value).strip()
        return '' if text.lower() in ('nan', 'none') else text

    created_count = 0
    updated_count = 0
    errors: List[str] = []

    # Define allowed values for structure category (optional)
    allowed_structure_categories = ['type-I', 'type-II', 'type-III', 'Special']

    # autoflush=False means pending inserts are invisible to per-row queries, so a
    # repeated piece_mark_no in the same file would violate the unique constraint.
    existing_rows = db.query(StructureMaterialRegister).filter(
        StructureMaterialRegister.project_id == project_id
    ).all()
    by_piece_mark = {r.piece_mark_no: r for r in existing_rows}

    for idx, row in enumerate(records, start=2):
        try:
            nrow = { _norm_key(k): v for k, v in (row or {}).items() }
            piece = _cell_text(nrow.get('piece_mark_no'))
            # Accept the same spellings as the master joint list ("Type-I", "TYPE I", "type 1", ...)
            category = normalize_inspection_category(_cell_text(nrow.get('structure_category'))) or ''
            spec_val = _cell_text(nrow.get('structure_spec'))

            if not piece:
                raise ValueError('piece_mark_no required')
            # Tolerate repeated header rows from paged/filtered exports.
            if re.sub(r'[^a-z0-9]', '', piece.lower()) in ('piecemarkno', 'piecemarknumber'):
                continue

            # Structure Category is now optional but must be one of allowed values if provided
            if category and category not in allowed_structure_categories:
                raise ValueError(f'structure_category must be one of: {", ".join(allowed_structure_categories)}')
            
            # structure_spec is now optional - no validation required
            
            data = {
                'project_id': project_id,
                'piece_mark_no': piece,
                'material_type': (_cell_text(nrow.get('material_type')) or None),
                'grade': (_cell_text(nrow.get('grade')) or None),
                'thickness': (_cell_text(nrow.get('thickness')) or None),
                'heat_no': (_cell_text(nrow.get('heat_no')) or None),
                'structure_spec': (spec_val or None),
                'structure_category': category,
                'drawing_no': (_cell_text(nrow.get('drawing_no')) or None),
                'drawing_rev': (_cell_text(nrow.get('drawing_rev')) or None),
                'block_no': (_cell_text(nrow.get('block_no')) or None),
                'material_report_no': (_cell_text(nrow.get('material_report_no')) or None),
                'inspection_status': (_cell_text(nrow.get('inspection_status')) or 'pending')
            }
            
            s = (data['inspection_status'] or 'pending').lower()
            if s not in ('pending', 'inspected', 'rejected'):
                s = 'pending'
            data['inspection_status'] = s
            
            # Limit to model columns
            model_columns = {c.name for c in StructureMaterialRegister.__table__.columns}
            final_data = {k: v for k, v in data.items() if k in model_columns}
            # Upsert by piece_mark_no
            target = by_piece_mark.get(piece)
            if target:
                for k, v in final_data.items():
                    if k != 'project_id' and v is not None:
                        setattr(target, k, v)
                updated_count += 1
            else:
                target = StructureMaterialRegister(**final_data)
                db.add(target)
                by_piece_mark[piece] = target
                created_count += 1
        except Exception as e:
            errors.append(f"Row {idx}: {str(e)}")

    try:
        db.flush()
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=400, detail="Duplicate piece mark in the uploaded file")
    except Exception as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=f"Failed to save materials: {str(e)}")
    
    return {"created": created_count, "updated": updated_count, "errors": errors or None}

@router.post("/structure/material-register/upload/preview")
def preview_structure_material_register_upload(
    project_id: int = Query(...),
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    current_user: UserModel = Depends(require_editor),
):
    """Dry-run material register CSV/XLSX validation; no database writes (UX-004)."""
    project = db.query(ProjectModel).filter(ProjectModel.id == project_id).first()
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")
    ensure_project_access(db, current_user, project.id)
    payload = prepare_upload(file)
    from app.utils.upload_preview import preview_material_register

    try:
        return preview_material_register(db, project_id, payload.filename, payload.raw)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Preview failed: {exc}")

@router.put("/structure/material-register/{material_id}", response_model=StructureMaterialRegisterSchema)
def update_structure_material_register(
    material_id: int,
    payload: dict,
    db: Session = Depends(get_db),
    current_user: UserModel = Depends(require_editor)
):
    rec = db.query(StructureMaterialRegister).filter(StructureMaterialRegister.id == material_id).first()
    if not rec:
        raise HTTPException(status_code=404, detail="Material record not found")
    project = db.query(ProjectModel).filter(ProjectModel.id == rec.project_id).first()
    ensure_project_access(db, current_user, project.id)
    
    from app.utils.optimistic import conflict_detail, extract_expected_version, timestamps_equal

    expected_version = extract_expected_version(payload)
    if expected_version is not None and not timestamps_equal(expected_version, rec.updated_at):
        raise HTTPException(
            status_code=409,
            detail=conflict_detail(
                "This record was modified by someone else. Reload the latest record and try again.",
                rec,
                StructureMaterialRegisterSchema,
            ),
        )

    # Validate structure category if provided in payload (accept "Type-I", "TYPE I", "type 1", ...)
    allowed_structure_categories = ['type-I', 'type-II', 'type-III', 'Special']
    if 'structure_category' in payload and payload['structure_category']:
        payload = dict(payload)
        payload['structure_category'] = normalize_inspection_category(payload['structure_category'])
        if payload['structure_category'] not in allowed_structure_categories:
            raise HTTPException(
                status_code=400,
                detail=f'structure_category must be one of: {", ".join(allowed_structure_categories)}'
            )
    
    # Exclude read-only fields
    excluded_fields = {'id', 'project_id', 'created_at', 'updated_at', 'expected_updated_at', 'created_by', 'updated_by'}
    
    for k, v in payload.items():
        if k in excluded_fields:
            continue

        # Handle field mapping from frontend to backend
        if k == 'spec':
            k = 'structure_spec'
        
        if hasattr(rec, k):
            setattr(rec, k, v)
    rec.updated_at = datetime.utcnow()
    
    try:
        db.commit()
        db.refresh(rec)
    except Exception as e:
        db.rollback()
        raise HTTPException(status_code=500, detail=f"Database error occurred: {str(e)}")
        
    return rec

@router.delete("/structure/material-register/{material_id}")
def delete_structure_material_register(
    material_id: int,
    db: Session = Depends(get_db),
    current_user: UserModel = Depends(require_editor)
):
    rec = db.query(StructureMaterialRegister).filter(StructureMaterialRegister.id == material_id).first()
    if not rec:
        raise HTTPException(status_code=404, detail="Material record not found")
    project = db.query(ProjectModel).filter(ProjectModel.id == rec.project_id).first()
    ensure_project_access(db, current_user, project.id)
    db.delete(rec)
    db.commit()
    return {"message": "Structure material record deleted successfully"}

# Structure Fit-up Inspection Routes
@router.get("/structure/fitup-inspection", response_model=List[StructureFitUpInspectionSchema])
def get_structure_fitup_inspections(
    response: Response,
    skip: int = 0,
    limit: int = Query(1000, ge=1, le=5000),
    sort: Optional[str] = Query(None, description="Comma-separated sort fields; prefix with - for descending"),
    project_id: Optional[int] = Query(None),
    draw_no: Optional[str] = Query(None),
    joint_no: Optional[str] = Query(None),
    piece_mark: Optional[str] = Query(None),
    fit_up_report_no: Optional[str] = Query(None),
    fit_up_result: Optional[str] = Query(None),
    db: Session = Depends(get_db),
    current_user: UserModel = Depends(get_current_user)
):
    query = db.query(StructureFitUpInspection)
    
    if project_id:
        project = db.query(ProjectModel).filter(ProjectModel.id == project_id).first()
        if not project:
            raise HTTPException(status_code=404, detail="Project not found")
        ensure_project_access(db, current_user, project.id)
        query = query.filter(StructureFitUpInspection.project_id == project_id)
    else:
        if current_user.role != 'admin':
            user_project_ids = get_user_project_ids(db, current_user)
            query = query.filter(StructureFitUpInspection.project_id.in_(user_project_ids))
    if draw_no:
        query = query.filter(StructureFitUpInspection.draw_no.ilike(f"%{draw_no.strip()}%"))
    if joint_no:
        query = query.filter(StructureFitUpInspection.joint_no.ilike(f"%{joint_no.strip()}%"))
    if piece_mark:
        pattern = f"%{piece_mark.strip()}%"
        query = query.filter(or_(
            StructureFitUpInspection.part1_piece_mark_no.ilike(pattern),
            StructureFitUpInspection.part2_piece_mark_no.ilike(pattern),
        ))
    if fit_up_report_no:
        query = query.filter(StructureFitUpInspection.fit_up_report_no.ilike(f"%{fit_up_report_no.strip()}%"))
    if fit_up_result:
        query = query.filter(func.lower(StructureFitUpInspection.fit_up_result) == fit_up_result.strip().lower())
    
    return paginate_query(
        query,
        response=response,
        skip=skip,
        limit=limit,
        sort=sort,
        sortable={name: getattr(StructureFitUpInspection, name) for name in (
            "id", "draw_no", "joint_no", "fit_up_report_no", "fit_up_result",
            "fit_up_date", "created_at", "updated_at",
        )},
    )

@router.get("/structure/fitup-inspection/filters")
def get_structure_fitup_filters(
    project_id: Optional[int] = Query(None),
    db: Session = Depends(get_db),
    current_user: UserModel = Depends(get_current_user)
):
    query = db.query(StructureFitUpInspection)
    if project_id:
        project = db.query(ProjectModel).filter(ProjectModel.id == project_id).first()
        if not project:
            raise HTTPException(status_code=404, detail="Project not found")
        ensure_project_access(db, current_user, project.id)
        query = query.filter(StructureFitUpInspection.project_id == project_id)
    else:
        if current_user.role != 'admin':
            user_project_ids = get_user_project_ids(db, current_user)
            query = query.filter(StructureFitUpInspection.project_id.in_(user_project_ids))

    rows = query.all()
    def uniq(vals):
        return sorted([v for v in set([str(x).strip() for x in vals if x]) if v])

    return {
        "structure_category": uniq([r.structure_category for r in rows]),
        "drawing_rev": uniq([r.drawing_rev for r in rows]),
        "joint_no": uniq([r.joint_no for r in rows]),
        "fit_up_report_no": uniq([r.fit_up_report_no for r in rows]),
        "fit_up_result": uniq([r.fit_up_result for r in rows])
    }

@router.get("/structure/fitup-inspection/pending-final", response_model=List[StructureFitUpInspectionSchema])
def get_pending_final_inspections(
    project_id: int,
    db: Session = Depends(get_db),
    current_user: UserModel = Depends(get_current_user)
):
    project = db.query(ProjectModel).filter(ProjectModel.id == project_id).first()
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")
    
    ensure_project_access(db, current_user, project.id)

    # Subquery for existing final inspections fitup_ids
    existing_finals = db.query(StructureFinalInspection.fitup_id).filter(
        StructureFinalInspection.project_id == project_id,
        StructureFinalInspection.fitup_id.isnot(None)
    )
    
    # Query fitups: accepted and not in final inspections
    pending_fitups = db.query(StructureFitUpInspection).filter(
        StructureFitUpInspection.project_id == project_id,
        func.lower(StructureFitUpInspection.fit_up_result) == 'accepted',
        ~StructureFitUpInspection.id.in_(existing_finals)
    ).all()
    
    return pending_fitups

@router.post("/structure/fitup-inspection", response_model=StructureFitUpInspectionSchema)
def create_structure_fitup_inspection(
    fitup: StructureFitUpInspectionCreate,
    db: Session = Depends(get_db),
    current_user: UserModel = Depends(require_editor)
):
    try:
        project = db.query(ProjectModel).filter(ProjectModel.id == fitup.project_id).first()
        if not project:
            raise HTTPException(status_code=404, detail="Project not found")
        ensure_project_access(db, current_user, fitup.project_id)

        # Check if joint already has fit-up record
        if fitup.draw_no and fitup.structure_category and fitup.page_no and fitup.drawing_rev and fitup.joint_no:
            existing_fitup = db.query(StructureFitUpInspection).filter(
                StructureFitUpInspection.project_id == fitup.project_id,
                StructureFitUpInspection.draw_no == fitup.draw_no,
                StructureFitUpInspection.structure_category == fitup.structure_category,
                StructureFitUpInspection.page_no == fitup.page_no,
                StructureFitUpInspection.drawing_rev == fitup.drawing_rev,
                StructureFitUpInspection.joint_no == fitup.joint_no
            ).first()
            
            if existing_fitup:
                raise HTTPException(
                    status_code=400, 
                    detail=f"Joint {fitup.joint_no} already has a fit-up record (ID: {existing_fitup.id})"
                )
        
        fitup_data = fitup.model_dump()
        if fitup_data.get("fit_up_date"):
            try:
                val = fitup_data["fit_up_date"]
                if isinstance(val, str):
                    fitup_data["fit_up_date"] = datetime.fromisoformat(val.replace("Z", "+00:00"))
            except Exception:
                fitup_data["fit_up_date"] = None
        
        db_fitup = StructureFitUpInspection(**fitup_data)
        db.add(db_fitup)
        db.commit()
        db.refresh(db_fitup)
        
        # Update master joint status
        try:
            joint = None
            if db_fitup.master_joint_id:
                joint = db.query(StructureMasterJointList).filter(StructureMasterJointList.id == db_fitup.master_joint_id).first()
            if not joint:
                joint = db.query(StructureMasterJointList).filter(
                    StructureMasterJointList.project_id == db_fitup.project_id,
                    StructureMasterJointList.draw_no == (db_fitup.draw_no or ""),
                    StructureMasterJointList.structure_category == (db_fitup.structure_category or ""),
                    StructureMasterJointList.page_no == (db_fitup.page_no or ""),
                    StructureMasterJointList.drawing_rev == (db_fitup.drawing_rev or ""),
                    StructureMasterJointList.joint_no == (db_fitup.joint_no or "")
                ).first()
            if joint:
                if db_fitup.fit_up_report_no:
                    joint.fit_up_report_no = db_fitup.fit_up_report_no
                if (db_fitup.fit_up_result or '').lower() == 'accepted' and db_fitup.fit_up_report_no:
                    joint.fitup_status = db_fitup.fit_up_report_no
                db.commit()
        except Exception as e:
            # Log error but don't fail the operation
            logging.warning(f"Failed to update master joint status: {str(e)}")
        
        return db_fitup
        
    except HTTPException:
        raise
    except Exception as e:
        db.rollback()
        logging.error(f"Error creating structure fit-up inspection: {str(e)}")
        raise HTTPException(
            status_code=500, 
            detail=f"Failed to create fit-up inspection: {str(e)}"
        )

@router.put("/structure/fitup-inspection/{fitup_id}", response_model=StructureFitUpInspectionSchema)
def update_structure_fitup_inspection(
    fitup_id: int,
    fitup_update: dict,
    db: Session = Depends(get_db),
    current_user: UserModel = Depends(require_editor)
):
    fitup = db.query(StructureFitUpInspection).filter(StructureFitUpInspection.id == fitup_id).first()
    if not fitup:
        raise HTTPException(status_code=404, detail="Structure fit-up inspection not found")
    
    # Check project access
    project = db.query(ProjectModel).filter(ProjectModel.id == fitup.project_id).first()
    ensure_project_access(db, current_user, project.id)
    
    if (current_user.role or '').lower() == 'inspector':
        s = (fitup.fit_up_result or '').lower()
        if s == 'accepted':
            raise HTTPException(status_code=403, detail="Not authorized to edit accepted fit-up as inspector")
    
    update_data = fitup_update if isinstance(fitup_update, dict) else fitup_update.model_dump(exclude_unset=True)
    immutable = {'id', 'project_id', 'created_at'}
    for k in list(update_data.keys()):
        if k in immutable:
            update_data.pop(k, None)
    
    # Handle datetime conversion for fit_up_date
    if "fit_up_date" in update_data and update_data["fit_up_date"]:
        try:
            val = update_data["fit_up_date"]
            if isinstance(val, str):
                from datetime import datetime
                update_data["fit_up_date"] = datetime.fromisoformat(val.replace("Z", "+00:00"))
        except Exception:
            update_data["fit_up_date"] = None
    
    before = _audit_snapshot(fitup)
    
    for field, value in update_data.items():
        setattr(fitup, field, value)
    try:
        fitup.updated_by = current_user.email
    except Exception:
        pass
    
    db.commit()
    db.refresh(fitup)
    try:
        joint = None
        if fitup.master_joint_id:
            joint = db.query(StructureMasterJointList).filter(StructureMasterJointList.id == fitup.master_joint_id).first()
        if not joint:
            joint = db.query(StructureMasterJointList).filter(
                StructureMasterJointList.project_id == fitup.project_id,
                StructureMasterJointList.draw_no == (fitup.draw_no or ""),
                StructureMasterJointList.structure_category == (fitup.structure_category or ""),
                StructureMasterJointList.page_no == (fitup.page_no or ""),
                StructureMasterJointList.drawing_rev == (fitup.drawing_rev or ""),
                StructureMasterJointList.joint_no == (fitup.joint_no or "")
            ).first()
        if joint:
            if fitup.fit_up_report_no:
                joint.fit_up_report_no = fitup.fit_up_report_no
            if (fitup.fit_up_result or '').lower() == 'accepted' and fitup.fit_up_report_no:
                joint.fitup_status = fitup.fit_up_report_no
            db.commit()
    except Exception:
        pass
    return fitup

@router.post("/structure/fitup-inspection/bulk-from-master-joints")
def bulk_create_or_update_fitup_from_master_joints(
    master_joint_ids: List[int] = Body(..., description="List of master joint IDs to create or update fit-up records from"),
    db: Session = Depends(get_db),
    current_user: UserModel = Depends(require_editor)
):
    """
    Bulk create or update structure fit-up inspection records from selected master joints.
    If a fit-up already exists for a joint, its joint/material reference fields are refreshed from master joint data.
    """
    if not master_joint_ids:
        raise HTTPException(status_code=400, detail="No master joint IDs provided")

    def _normalize_fitup_result(status_value: Optional[str]) -> Optional[str]:
        if not status_value:
            return None
        normalized = status_value.strip().lower()
        if normalized in {"accepted", "rejected", "pending"}:
            return normalized
        return None

    created_count = 0
    updated_count = 0
    skipped_count = 0
    errors = []
    touched_fitups = []

    for master_joint_id in master_joint_ids:
        try:
            joint = db.query(StructureMasterJointList).filter(
                StructureMasterJointList.id == master_joint_id
            ).first()
            if not joint:
                errors.append(f"Master Joint ID {master_joint_id}: Not found")
                skipped_count += 1
                continue

            project = db.query(ProjectModel).filter(ProjectModel.id == joint.project_id).first()
            if not project:
                errors.append(f"Master Joint ID {master_joint_id}: Project not found")
                skipped_count += 1
                continue

            if not user_can_access_project(db, current_user, project.id if project else None):
                errors.append(f"Master Joint ID {master_joint_id}: Not authorized to access this project")
                skipped_count += 1
                continue

            existing_fitup = db.query(StructureFitUpInspection).filter(
                StructureFitUpInspection.master_joint_id == joint.id
            ).first()

            if not existing_fitup:
                existing_fitup = db.query(StructureFitUpInspection).filter(
                    StructureFitUpInspection.project_id == joint.project_id,
                    StructureFitUpInspection.draw_no == (joint.draw_no or ""),
                    StructureFitUpInspection.structure_category == (joint.structure_category or ""),
                    StructureFitUpInspection.page_no == (joint.page_no or ""),
                    StructureFitUpInspection.drawing_rev == (joint.drawing_rev or ""),
                    StructureFitUpInspection.joint_no == (joint.joint_no or "")
                ).first()

            fitup_result = _normalize_fitup_result(joint.fitup_status)
            fitup_payload = {
                "project_id": joint.project_id,
                "master_joint_id": joint.id,
                "block_no": joint.block_no,
                "draw_no": joint.draw_no,
                "structure_category": joint.structure_category,
                "page_no": joint.page_no,
                "drawing_rev": joint.drawing_rev,
                "joint_no": joint.joint_no,
                "weld_type": joint.weld_type,
                "weld_length": joint.weld_length,
                "part1_piece_mark_no": joint.part1_piece_mark_no,
                "part2_piece_mark_no": joint.part2_piece_mark_no,
                "inspection_category": joint.inspection_category,
                "fit_up_report_no": joint.fit_up_report_no or None,
            }
            if fitup_result:
                fitup_payload["fit_up_result"] = fitup_result

            if existing_fitup:
                for field, value in fitup_payload.items():
                    setattr(existing_fitup, field, value)
                try:
                    existing_fitup.updated_by = current_user.email
                except Exception:
                    pass
                db.commit()
                db.refresh(existing_fitup)
                touched_fitups.append(existing_fitup)
                updated_count += 1
            else:
                new_fitup = StructureFitUpInspection(**fitup_payload)
                try:
                    new_fitup.updated_by = current_user.email
                except Exception:
                    pass
                db.add(new_fitup)
                db.commit()
                db.refresh(new_fitup)
                touched_fitups.append(new_fitup)
                created_count += 1

        except Exception as e:
            db.rollback()
            errors.append(f"Master Joint ID {master_joint_id}: {str(e)}")
            skipped_count += 1

    return {
        "message": f"Processed {len(master_joint_ids)} selected master joints",
        "created_count": created_count,
        "updated_count": updated_count,
        "skipped_count": skipped_count,
        "fitup_ids": [fitup.id for fitup in touched_fitups],
        "errors": errors if errors else None,
    }

@router.delete("/structure/fitup-inspection/{fitup_id}")
def delete_structure_fitup_inspection(
    fitup_id: int,
    db: Session = Depends(get_db),
    current_user: UserModel = Depends(require_admin)
):
    fitup = db.query(StructureFitUpInspection).filter(StructureFitUpInspection.id == fitup_id).first()
    if not fitup:
        raise HTTPException(status_code=404, detail="Structure fit-up inspection not found")
    
    # Check project access
    project = db.query(ProjectModel).filter(ProjectModel.id == fitup.project_id).first()
    ensure_project_access(db, current_user, project.id)
    
    before = _audit_snapshot(fitup)
    db.delete(fitup)
    db.commit()
    try:
        _audit("structure_fitup", "delete", current_user, before=before, after=None, record_id=fitup.id, project_id=fitup.project_id)
    except Exception:
        pass
    return {"message": "Structure fit-up inspection deleted successfully"}

@router.post("/structure/fitup-inspection/sync-materials")
def sync_structure_fitup_materials(
    project_id: int = Query(..., description="Project ID to sync records for"),
    fitup_ids: Optional[List[int]] = Body(None, description="Optional list of fitup IDs to sync. If None, syncs all for project."),
    db: Session = Depends(get_db),
    current_user: UserModel = Depends(require_editor)
):
    project = db.query(ProjectModel).filter(ProjectModel.id == project_id).first()
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")
    ensure_project_access(db, current_user, project.id)

    query = db.query(StructureFitUpInspection).filter(StructureFitUpInspection.project_id == project_id)
    if fitup_ids:
        query = query.filter(StructureFitUpInspection.id.in_(fitup_ids))
    
    records = query.all()
    updated_count = 0
    
    # Helper to lookup material
    # Cache materials to avoid repeated queries if many records have same piece mark
    material_cache = {}
    
    def get_material(piece_mark):
        if not piece_mark: return None
        pm_clean = piece_mark.strip()
        if not pm_clean: return None
        
        if pm_clean in material_cache: return material_cache[pm_clean]
        
        mat = db.query(StructureMaterialRegister).filter(
            StructureMaterialRegister.project_id == project_id,
            StructureMaterialRegister.piece_mark_no == pm_clean
        ).first()
        if mat:
            material_cache[pm_clean] = mat
        return mat

    for rec in records:
        changed = False
        # Part 1
        if rec.part1_piece_mark_no:
            mat = get_material(rec.part1_piece_mark_no)
            if mat:
                if rec.part1_material_type != mat.material_type: rec.part1_material_type = mat.material_type; changed = True
                if rec.part1_grade != mat.grade: rec.part1_grade = mat.grade; changed = True
                if rec.part1_thickness != mat.thickness: rec.part1_thickness = mat.thickness; changed = True
                if rec.part1_heat_no != mat.heat_no: rec.part1_heat_no = mat.heat_no; changed = True
        
        # Part 2
        if rec.part2_piece_mark_no:
            mat = get_material(rec.part2_piece_mark_no)
            if mat:
                if rec.part2_material_type != mat.material_type: rec.part2_material_type = mat.material_type; changed = True
                if rec.part2_grade != mat.grade: rec.part2_grade = mat.grade; changed = True
                if rec.part2_thickness != mat.thickness: rec.part2_thickness = mat.thickness; changed = True
                if rec.part2_heat_no != mat.heat_no: rec.part2_heat_no = mat.heat_no; changed = True
        
        if changed:
            updated_count += 1
            # Update updated_by/at if desired, or leave as silent sync
            
    if updated_count > 0:
        db.commit()
        
    return {"message": f"Synced {updated_count} records", "updated_count": updated_count}

# Structure Final Inspection Routes
@router.get("/structure/final-inspection", response_model=List[StructureFinalInspectionSchema])
def get_structure_final_inspections(
    response: Response,
    skip: int = 0,
    limit: int = Query(1000, ge=1, le=5000),
    sort: Optional[str] = Query(None, description="Comma-separated sort fields; prefix with - for descending"),
    project_id: Optional[int] = Query(None),
    structure_category: Optional[str] = Query(None),
    draw_no: Optional[str] = Query(None),
    joint_no: Optional[str] = Query(None),
    final_report_no: Optional[str] = Query(None),
    final_result: Optional[str] = Query(None),
    db: Session = Depends(get_db),
    current_user: UserModel = Depends(get_current_user)
):
    query = db.query(StructureFinalInspection).options(joinedload(StructureFinalInspection.fitup))
    
    if project_id:
        project = db.query(ProjectModel).filter(ProjectModel.id == project_id).first()
        if not project:
            raise HTTPException(status_code=404, detail="Project not found")
        ensure_project_access(db, current_user, project.id)
        query = query.filter(StructureFinalInspection.project_id == project_id)
    else:
        if current_user.role != 'admin':
            user_project_ids = get_user_project_ids(db, current_user)
            query = query.filter(StructureFinalInspection.project_id.in_(user_project_ids))
    if structure_category:
        query = query.filter(func.lower(StructureFinalInspection.structure_category) == structure_category.strip().lower())
    if draw_no:
        query = query.filter(func.lower(StructureFinalInspection.draw_no) == draw_no.strip().lower())
    if joint_no:
        query = query.filter(StructureFinalInspection.joint_no.ilike(f"%{joint_no.strip()}%"))
    if final_report_no:
        query = query.filter(StructureFinalInspection.final_report_no.ilike(f"%{final_report_no.strip()}%"))
    if final_result:
        query = query.filter(func.lower(StructureFinalInspection.final_result) == final_result.strip().lower())
    
    final_inspections = paginate_query(
        query,
        response=response,
        skip=skip,
        limit=limit,
        sort=sort,
        sortable={name: getattr(StructureFinalInspection, name) for name in (
            "id", "joint_no", "draw_no", "final_report_no", "final_result",
            "created_at", "updated_at",
        )},
    )
    
    # Add joint information from fit-up records
    for final_inspection in final_inspections:
        if final_inspection.fitup:
            final_inspection.draw_no = final_inspection.fitup.draw_no
            final_inspection.structure_category = final_inspection.fitup.structure_category
            final_inspection.page_no = final_inspection.fitup.page_no
            # Note: StructureFinalInspection doesn't have drawing_rev column
            final_inspection.drawing_rev = final_inspection.fitup.drawing_rev
            final_inspection.joint_no = final_inspection.fitup.joint_no
    
    return final_inspections

@router.get("/structure/final-inspection/filters")
def get_structure_final_filters(
    project_id: Optional[int] = Query(None),
    db: Session = Depends(get_db),
    current_user: UserModel = Depends(get_current_user)
):
    query = db.query(StructureFinalInspection)
    if project_id:
        project = db.query(ProjectModel).filter(ProjectModel.id == project_id).first()
        if not project:
            raise HTTPException(status_code=404, detail="Project not found")
        ensure_project_access(db, current_user, project.id)
        query = query.filter(StructureFinalInspection.project_id == project_id)
    else:
        if current_user.role != 'admin':
            user_project_ids = get_user_project_ids(db, current_user)
            query = query.filter(StructureFinalInspection.project_id.in_(user_project_ids))

    rows = query.all()
    def uniq(vals):
        return sorted([v for v in set([str(x).strip() for x in vals if x]) if v])

    # Get drawing_rev from related fitup records
    drawing_revs = []
    structure_categories = []
    joint_nos = []
    final_report_nos = []
    final_results = []
    draw_nos = []
    
    for r in rows:
        # Get structure_category from final inspection
        if r.structure_category:
            structure_categories.append(r.structure_category)
            
        # Get draw_no from final inspection
        if r.draw_no:
            draw_nos.append(r.draw_no)
        
        # Get joint_no from final inspection
        if r.joint_no:
            joint_nos.append(r.joint_no)
        
        # Get final_report_no from final inspection
        if r.final_report_no:
            final_report_nos.append(r.final_report_no)
        
        # Get final_result from final inspection
        if r.final_result:
            final_results.append(r.final_result)
        
        # Get drawing_rev from related fitup records
        if r.fitup_id:
            fitup = db.query(StructureFitUpInspection).filter(StructureFitUpInspection.id == r.fitup_id).first()
            if fitup and fitup.drawing_rev:
                drawing_revs.append(fitup.drawing_rev)
    
    return {
        "structure_category": uniq(structure_categories),
        "draw_no": uniq(draw_nos),
        "drawing_rev": uniq(drawing_revs),
        "joint_no": uniq(joint_nos),
        "final_report_no": uniq(final_report_nos),
        "final_result": uniq(final_results)
    }

@router.post("/structure/final-inspection", response_model=StructureFinalInspectionSchema)
def create_structure_final_inspection(
    final: StructureFinalInspectionCreate,
    db: Session = Depends(get_db),
    current_user: UserModel = Depends(require_editor)
):
    project = db.query(ProjectModel).filter(ProjectModel.id == final.project_id).first()
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")
    ensure_project_access(db, current_user, final.project_id)

    # Verify fitup exists if fitup_id is provided
    if final.fitup_id:
        fitup = db.query(StructureFitUpInspection).filter(StructureFitUpInspection.id == final.fitup_id).first()
        if not fitup:
            raise HTTPException(status_code=404, detail="Structure fit-up inspection not found")
        if fitup.project_id != final.project_id:
            raise HTTPException(status_code=400, detail="Fit-up and Final must belong to the same project")
        
        # Inherit Block No from Fit-up
        if not final.block_no and fitup.block_no:
            final.block_no = fitup.block_no
            
    # Auto-lookup from Master Joint List based on Block No + Joint No
    if final.block_no and final.joint_no:
        master_joint = db.query(StructureMasterJointList).filter(
            StructureMasterJointList.project_id == final.project_id,
            StructureMasterJointList.block_no == final.block_no,
            StructureMasterJointList.joint_no == final.joint_no
        ).first()
        
        if master_joint:
            final.draw_no = master_joint.draw_no
            final.structure_category = master_joint.structure_category
            final.page_no = master_joint.page_no
            # Also inherit drawing_rev if available, though not explicitly requested, it usually goes with drawing info
            # Note: StructureFinalInspection doesn't have drawing_rev column, so we don't set it
            # if hasattr(master_joint, 'drawing_rev') and not final.drawing_rev:
            #     final.drawing_rev = master_joint.drawing_rev

    data = final.model_dump()
    # Remove drawing_rev if present, as it's not in the model
    if 'drawing_rev' in data:
        data.pop('drawing_rev')
        
    if not data.get('welder_validity') and data.get('welder_no'):
        w = db.query(WelderRegister).filter(WelderRegister.project_id == final.project_id, WelderRegister.welder_no == data.get('welder_no')).first()
        if w and getattr(w, 'validity', None):
            data['welder_validity'] = w.validity
    
    # Auto-lookup thickness from fit-up records based on draw_no and joint_no
    
    db_final = StructureFinalInspection(**data)
    db.add(db_final)
    db.commit()
    db.refresh(db_final)
    # Create persistent NDT status record for this final
    existing = db.query(StructureNDTStatusRecord).filter(StructureNDTStatusRecord.final_id == db_final.id).first()
    if not existing:
        fitup = None
        if db_final.fitup_id:
            fitup = db.query(StructureFitUpInspection).filter(StructureFitUpInspection.id == db_final.fitup_id).first()
            
        m = getattr(db_final, 'ndt_type', None)
        parts = [p.strip() for p in re.split(r"[,;/\s]+", m or "") if p.strip()]
        
        # Safely get attributes from fitup if it exists
        def get_fitup_attr(attr, default=None):
            return getattr(fitup, attr, default) if fitup else default

        # Try to get thickness from master joint if available
        thickness_val = None
        if fitup and fitup.master_joint:
             thickness_val = fitup.master_joint.thickness
        
        # If not in master joint, try to get from fitup parts (use part1 as default or max?)
        if not thickness_val and fitup:
             thickness_val = fitup.part1_thickness or fitup.part2_thickness

        rec = StructureNDTStatusRecord(
            project_id=db_final.project_id,
            final_id=db_final.id,
            draw_no=(get_fitup_attr('draw_no') or getattr(db_final, 'draw_no', None)),
            structure_category=(get_fitup_attr('structure_category') or getattr(db_final, 'structure_category', None)),
            page_no=(get_fitup_attr('page_no') or getattr(db_final, 'page_no', None)),
            drawing_rev=(get_fitup_attr('drawing_rev') or getattr(db_final, 'drawing_rev', None)),
            joint_no=(get_fitup_attr('joint_no') or getattr(db_final, 'joint_no', None)),
            weld_type=(get_fitup_attr('weld_type') or getattr(db_final, 'weld_type', None)),
            welder_no=db_final.welder_no,
            weld_length=db_final.weld_length,
            rejected_length=0.0,
            weld_site=get_fitup_attr('weld_site'),
            thickness=thickness_val,
            ndt_type=(parts[0] if len(parts) == 1 else None),
        )
        db.add(rec)
        db.commit()
    try:
        joint = None
        # Priority 1: Find via Fitup -> MasterJoint relation
        if db_final.fitup_id:
            fitup = db.query(StructureFitUpInspection).filter(StructureFitUpInspection.id == db_final.fitup_id).first()
            if fitup and fitup.master_joint_id:
                joint = db.query(StructureMasterJointList).filter(StructureMasterJointList.id == fitup.master_joint_id).first()
        
        # Priority 2: Find via Block No + Joint No (Fallback)
        if not joint:
            joint = db.query(StructureMasterJointList).filter(
                StructureMasterJointList.project_id == db_final.project_id,
                StructureMasterJointList.block_no == (db_final.block_no or ""),
                StructureMasterJointList.joint_no == (db_final.joint_no or ""),
            ).first()
        
        if joint and (db_final.final_result or '').lower() == 'accepted' and db_final.final_report_no:
            joint.final_report_no = db_final.final_report_no
            joint.final_status = 'accepted'
            db.commit()
    except Exception:
        pass
    return db_final

@router.put("/structure/final-inspection/bulk-update")
def bulk_update_final_inspections(
    final_ids: List[int] = Body(..., description="List of final inspection IDs to update"),
    update_data: dict = Body(..., description="Fields to update for all selected finals"),
    db: Session = Depends(get_db),
    current_user: UserModel = Depends(require_editor)
):
    """
    Bulk update multiple final inspections with the same field values.
    Only updates specified fields: welder_no, wps_no, final_report_no, final_date, ndt_type, final_result
    """
    if not final_ids:
        raise HTTPException(status_code=400, detail="No final inspection IDs provided")
    
    if not update_data:
        raise HTTPException(status_code=400, detail="No update data provided")
    
    # Only allow specific fields to be updated in bulk
    allowed_fields = {'welder_no', 'wps_no', 'final_report_no', 'final_date', 'ndt_type', 'final_result'}
    update_fields = {k: v for k, v in update_data.items() if k in allowed_fields}
    
    if not update_fields:
        raise HTTPException(status_code=400, detail="No valid fields to update. Allowed fields: welder_no, wps_no, final_report_no, final_date, ndt_type, final_result")
    
    updated_count = 0
    errors = []
    
    for final_id in final_ids:
        try:
            # Get final inspection
            final = db.query(StructureFinalInspection).filter(StructureFinalInspection.id == final_id).first()
            if not final:
                errors.append(f"Final ID {final_id}: Not found")
                continue
            
            # Check project access
            project = db.query(ProjectModel).filter(ProjectModel.id == final.project_id).first()
            if not user_can_access_project(db, current_user, project.id if project else None):
                errors.append(f"Final ID {final_id}: Not authorized to access this project")
                continue
            
            # Check if inspector is trying to edit accepted final
            if (current_user.role or '').lower() == 'inspector':
                s = (final.final_result or '').lower()
                if s == 'accepted':
                    errors.append(f"Final ID {final_id}: Not authorized to edit accepted final as inspector")
                    continue
            
            # Apply updates
            for field, value in update_fields.items():
                if field == 'final_date' and value:
                    try:
                        if isinstance(value, str):
                            value = datetime.fromisoformat(value.replace("Z", "+00:00"))
                    except Exception:
                        value = None
                
                setattr(final, field, value)
            
            # Auto-fill welder_validity if welder_no changed
            if 'welder_no' in update_fields and update_fields['welder_no'] and not final.welder_validity:
                w = db.query(WelderRegister).filter(
                    WelderRegister.project_id == final.project_id,
                    WelderRegister.welder_no == update_fields['welder_no']
                ).first()
                if w and getattr(w, 'validity', None):
                    final.welder_validity = w.validity
            
            db.commit()
            updated_count += 1
            
            # Auto-sync to Master Joint List
            try:
                joint = None
                # Priority 1: Find via Fitup -> MasterJoint relation
                if final.fitup_id:
                    fitup = db.query(StructureFitUpInspection).filter(StructureFitUpInspection.id == final.fitup_id).first()
                    if fitup and fitup.master_joint_id:
                        joint = db.query(StructureMasterJointList).filter(StructureMasterJointList.id == fitup.master_joint_id).first()
                
                # Priority 2: Find via Block No + Joint No (Fallback)
                if not joint:
                    joint = db.query(StructureMasterJointList).filter(
                        StructureMasterJointList.project_id == final.project_id,
                        StructureMasterJointList.block_no == (final.block_no or ""),
                        StructureMasterJointList.joint_no == (final.joint_no or ""),
                    ).first()
                
                if joint and (final.final_result or '').lower() == 'accepted' and final.final_report_no:
                    joint.final_report_no = final.final_report_no
                    joint.final_status = 'accepted'
                    db.commit()
            except Exception:
                pass
            
        except Exception as e:
            db.rollback()
            errors.append(f"Final ID {final_id}: {str(e)}")
    
    return {
        "message": f"Updated {updated_count} final inspections",
        "updated_count": updated_count,
        "errors": errors if errors else None
    }


@router.put("/structure/final-inspection/{final_id}", response_model=StructureFinalInspectionSchema)
def update_structure_final_inspection(
    final_id: int,
    final_update: dict,
    db: Session = Depends(get_db),
    current_user: UserModel = Depends(require_editor)
):
    final = db.query(StructureFinalInspection).filter(StructureFinalInspection.id == final_id).first()
    if not final:
        raise HTTPException(status_code=404, detail="Structure final inspection not found")
    
    # Check project access
    project = db.query(ProjectModel).filter(ProjectModel.id == final.project_id).first()
    ensure_project_access(db, current_user, project.id)
    
    if (current_user.role or '').lower() == 'inspector':
        s = (final.final_result or '').lower()
        if s == 'accepted':
            raise HTTPException(status_code=403, detail="Not authorized to edit accepted final as inspector")
    
    update_data = final_update if isinstance(final_update, dict) else final_update.model_dump(exclude_unset=True)
    immutable = {'id', 'project_id', 'created_at', 'drawing_rev'}
    for k in list(update_data.keys()):
        if k in immutable:
            update_data.pop(k, None)
    
    # Normalize fitup_id: ignore falsy values like 0 or empty string
    if "fitup_id" in update_data and (not update_data["fitup_id"]):
        update_data.pop("fitup_id")
    
    # Handle datetime conversion for final_date
    if "final_date" in update_data and update_data["final_date"]:
        try:
            val = update_data["final_date"]
            if isinstance(val, str):
                update_data["final_date"] = datetime.fromisoformat(val.replace("Z", "+00:00"))
        except Exception:
            update_data["final_date"] = None
    
    # Verify fitup exists if fitup_id is being updated and not null
    if "fitup_id" in update_data and update_data["fitup_id"] is not None:
        fitup = db.query(StructureFitUpInspection).filter(StructureFitUpInspection.id == update_data["fitup_id"]).first()
        if not fitup:
            raise HTTPException(status_code=404, detail="Structure fit-up inspection not found")
        if fitup.project_id != final.project_id:
            raise HTTPException(status_code=400, detail="Fit-up and Final must belong to the same project")
    
    # Auto-fill welder_validity if welder_no changed and validity missing
    if (not update_data.get('welder_validity')) and update_data.get('welder_no'):
        w = db.query(WelderRegister).filter(WelderRegister.project_id == final.project_id, WelderRegister.welder_no == update_data.get('welder_no')).first()
        if w and getattr(w, 'validity', None):
            update_data['welder_validity'] = w.validity
    
    # Auto-lookup thickness from fit-up records if draw_no or joint_no are being updated
    for field, value in update_data.items():
        setattr(final, field, value)
    
    db.commit()
    db.refresh(final)
    try:
        joint = None
        # Priority 1: Find via Fitup -> MasterJoint relation
        if final.fitup_id:
            fitup = db.query(StructureFitUpInspection).filter(StructureFitUpInspection.id == final.fitup_id).first()
            if fitup and fitup.master_joint_id:
                joint = db.query(StructureMasterJointList).filter(StructureMasterJointList.id == fitup.master_joint_id).first()
        
        # Priority 2: Find via Block No + Joint No (Fallback)
        if not joint:
            joint = db.query(StructureMasterJointList).filter(
                StructureMasterJointList.project_id == final.project_id,
                StructureMasterJointList.block_no == (final.block_no or ""),
                StructureMasterJointList.joint_no == (final.joint_no or ""),
            ).first()
        
        if joint and (final.final_result or '').lower() == 'accepted' and final.final_report_no:
            joint.final_report_no = final.final_report_no
            joint.final_status = 'accepted'
            db.commit()
    except Exception:
        pass
    return final

@router.delete("/structure/final-inspection/{final_id}")
def delete_structure_final_inspection(
    final_id: int,
    db: Session = Depends(get_db),
    current_user: UserModel = Depends(require_admin)
):
    final = db.query(StructureFinalInspection).filter(StructureFinalInspection.id == final_id).first()
    if not final:
        raise HTTPException(status_code=404, detail="Structure final inspection not found")
    
    # Check project access
    project = db.query(ProjectModel).filter(ProjectModel.id == final.project_id).first()
    ensure_project_access(db, current_user, project.id)
    
    # Cascade delete dependent records referencing this final
    db.query(StructureNDTStatusRecord).filter(StructureNDTStatusRecord.final_id == final.id).delete(synchronize_session=False)
    db.query(StructureNDTRequest).filter(StructureNDTRequest.final_id == final.id).delete(synchronize_session=False)
    db.query(NDTTest).filter(NDTTest.final_id == final.id).delete(synchronize_session=False)

    before = _audit_snapshot(final)
    db.delete(final)
    db.commit()
    try:
        _audit("structure_final", "delete", current_user, before=before, after=None, record_id=final.id, project_id=final.project_id)
    except Exception:
        pass
    return {"message": "Structure final inspection deleted successfully"}

# Structure NDT Request Routes
@router.get("/structure/ndt-requests", response_model=List[StructureNDTRequestSchema])
def get_structure_ndt_requests(
    response: Response,
    skip: int = 0,
    limit: int = Query(1000, ge=1, le=5000),
    sort: Optional[str] = Query(None, description="Comma-separated sort fields; prefix with - for descending"),
    project_id: Optional[int] = Query(None),
    status: Optional[str] = Query(None),
    ndt_type: Optional[str] = Query(None),
    db: Session = Depends(get_db),
    current_user: UserModel = Depends(get_current_user)
):
    query = db.query(StructureNDTRequest)
    
    if project_id:
        project = db.query(ProjectModel).filter(ProjectModel.id == project_id).first()
        if not project:
            raise HTTPException(status_code=404, detail="Project not found")
        ensure_project_access(db, current_user, project.id)
        query = query.filter(StructureNDTRequest.project_id == project_id)
    else:
        if current_user.role != 'admin':
            user_project_ids = get_user_project_ids(db, current_user)
            query = query.filter(StructureNDTRequest.project_id.in_(user_project_ids))
    
    if status:
        query = query.filter(StructureNDTRequest.status == status)
    if ndt_type:
        query = query.filter(StructureNDTRequest.ndt_type.ilike(f"%{ndt_type.strip()}%"))
    
    return paginate_query(
        query,
        response=response,
        skip=skip,
        limit=limit,
        sort=sort,
        sortable={name: getattr(StructureNDTRequest, name) for name in (
            "id", "joint_no", "draw_no", "ndt_type", "status", "request_time",
            "created_at", "updated_at",
        )},
    )

@router.post("/structure/ndt-requests", response_model=StructureNDTRequestSchema)
def create_structure_ndt_request(
    ndt: StructureNDTRequestCreate,
    db: Session = Depends(get_db),
    current_user: UserModel = Depends(require_editor)
):
    project = db.query(ProjectModel).filter(ProjectModel.id == ndt.project_id).first()
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")
    ensure_project_access(db, current_user, ndt.project_id)

    # Validate that final_id is provided and the final inspection exists and is accepted
    if not ndt.final_id:
        raise HTTPException(status_code=400, detail="final_id is required to link NDT request to a final inspection")
    
    final = db.query(StructureFinalInspection).filter(StructureFinalInspection.id == ndt.final_id).first()
    if not final:
        raise HTTPException(status_code=404, detail="Structure final inspection not found")
    if final.project_id != ndt.project_id:
        raise HTTPException(status_code=400, detail="Final inspection and NDT request must belong to the same project")

    # Check if final inspection is accepted (case-insensitive)
    if (final.final_result or "").lower() != "accepted":
        raise HTTPException(status_code=400, detail="Only joints with accepted final inspection can be requested for NDT")
    
    # Auto-populate project details
    if not ndt.project_name:
        ndt.project_name = project.name
    if not ndt.project_code:
        ndt.project_code = project.code
    
    # Get fitup details to inherit joint information
    fitup = db.query(StructureFitUpInspection).filter(StructureFitUpInspection.id == final.fitup_id).first()
    if fitup:
        ndt.draw_no = fitup.draw_no
        ndt.structure_category = fitup.structure_category
        ndt.page_no = fitup.page_no
        ndt.drawing_rev = fitup.drawing_rev
        ndt.joint_no = fitup.joint_no
        ndt.weld_type = fitup.weld_type
        if hasattr(fitup, 'weld_process'):
            ndt.weld_process = fitup.weld_process
        
        # Get thickness from master joint if available, otherwise from fitup parts
        thickness_val = None
        if fitup.master_joint:
            thickness_val = fitup.master_joint.thickness
        if not thickness_val:
            thickness_val = fitup.part1_thickness or fitup.part2_thickness
        
        ndt.thickness = thickness_val
        ndt.block_no = getattr(fitup, 'block_no', None)
    else:
        ndt.draw_no = getattr(final, 'draw_no', ndt.draw_no)
        ndt.structure_category = getattr(final, 'structure_category', ndt.structure_category)
        ndt.page_no = getattr(final, 'page_no', ndt.page_no)
        ndt.drawing_rev = getattr(final, 'drawing_rev', ndt.drawing_rev)
        ndt.joint_no = getattr(final, 'joint_no', ndt.joint_no)
        ndt.weld_type = getattr(final, 'weld_type', ndt.weld_type)
        ndt.thickness = getattr(final, 'thickness', getattr(ndt, 'thickness', None))
        ndt.block_no = getattr(final, 'block_no', getattr(ndt, 'block_no', None))
    
    # If structure category, draw_no, or weld_length are still missing, try to get from master joint list
    if (not ndt.structure_category or not ndt.draw_no or not ndt.weld_size) and ndt.block_no and ndt.joint_no:
        master_joint = db.query(StructureMasterJointList).filter(
            StructureMasterJointList.project_id == ndt.project_id,
            StructureMasterJointList.block_no == ndt.block_no,
            StructureMasterJointList.joint_no == ndt.joint_no
        ).first()
        
        if master_joint:
            if not ndt.structure_category:
                ndt.structure_category = master_joint.structure_category
            if not ndt.draw_no:
                ndt.draw_no = master_joint.draw_no
            if not ndt.weld_size and master_joint.weld_length:
                ndt.weld_size = master_joint.weld_length
            if not ndt.page_no:
                ndt.page_no = master_joint.page_no
            if not ndt.drawing_rev:
                ndt.drawing_rev = master_joint.drawing_rev
    
    ndt.welder_no = final.welder_no
    ndt.weld_size = ndt.weld_size or final.weld_length
    
    # Auto-inherit inspection category from final inspection
    ndt.inspection_category = final.inspection_category or 'type-I'
    
    # Duplication guard by composite key
    existing_dup = db.query(StructureNDTRequest).filter(
        StructureNDTRequest.project_id == ndt.project_id,
        StructureNDTRequest.draw_no == ndt.draw_no,
        StructureNDTRequest.structure_category == ndt.structure_category,
        StructureNDTRequest.page_no == ndt.page_no,
        StructureNDTRequest.drawing_rev == ndt.drawing_rev,
        StructureNDTRequest.joint_no == ndt.joint_no,
        StructureNDTRequest.ndt_type == ndt.ndt_type,
    ).first()
    if existing_dup:
        raise HTTPException(status_code=400, detail="Duplicate NDT request for joint and method")

    ndt_data = ndt.model_dump()
    # Remove fields not in model
    if 'test_length' in ndt_data:
        del ndt_data['test_length']

    db_ndt = StructureNDTRequest(**ndt_data)
    db.add(db_ndt)
    db.commit()
    db.refresh(db_ndt)

    # Synchronize to NDT Status Page
    try:
        # Check for existing record with same final_id AND ndt_type
        method = ndt.ndt_type
        rec = db.query(StructureNDTStatusRecord).filter(
            StructureNDTStatusRecord.final_id == ndt.final_id,
            StructureNDTStatusRecord.ndt_type == method
        ).first()
        
        # Determine NDT result based on status (initially 'pending')
        result = "pending"
        
        if not rec:
            # Create new status record if it doesn't exist
            fitup = db.query(StructureFitUpInspection).filter(StructureFitUpInspection.id == final.fitup_id).first()
            
            # Ensure structure_category is available
            struct_cat = getattr(fitup, 'structure_category', None) or getattr(final, 'structure_category', None) or ndt.structure_category
            if not struct_cat:
                 # Try one last lookup from Master Joint if not found
                 mj = db.query(StructureMasterJointList).filter(
                     StructureMasterJointList.project_id == final.project_id,
                     StructureMasterJointList.block_no == (getattr(fitup, 'block_no', None) or getattr(final, 'block_no', None) or ndt.block_no),
                     StructureMasterJointList.joint_no == (getattr(fitup, 'joint_no', None) or getattr(final, 'joint_no', None) or ndt.joint_no)
                 ).first()
                 if mj:
                     struct_cat = mj.structure_category
            
            rec = StructureNDTStatusRecord(
                project_id=final.project_id,
                final_id=final.id,
                draw_no=(getattr(fitup, 'draw_no', None) or getattr(final, 'draw_no', None) or ndt.draw_no),
                structure_category=struct_cat,
                page_no=(getattr(fitup, 'page_no', None) or getattr(final, 'page_no', None) or ndt.page_no),
                drawing_rev=(getattr(fitup, 'drawing_rev', None) or getattr(final, 'drawing_rev', None) or ndt.drawing_rev),
                joint_no=(getattr(fitup, 'joint_no', None) or getattr(final, 'joint_no', None) or ndt.joint_no),
                weld_type=(getattr(fitup, 'weld_type', None) or getattr(final, 'weld_type', None) or ndt.weld_type),
                welder_no=final.welder_no,
                weld_length=ndt.weld_size or final.weld_length,
                rejected_length=0.0,
                weld_site=getattr(fitup, 'weld_site', None),
                thickness=ndt.thickness,
                block_no=(getattr(fitup, 'block_no', None) or getattr(final, 'block_no', None) or ndt.block_no),
                ndt_type=(method or None),
                ndt_result=result
            )
            db.add(rec)
        else:
            # Update existing record
            if method:
                rec.ndt_type = method
            rec.ndt_result = result
            rec.weld_length = ndt.weld_size
            if getattr(ndt, 'welder_no', None):
                rec.welder_no = ndt.welder_no
            # Update block_no if missing
            if not rec.block_no and ndt.block_no:
                rec.block_no = ndt.block_no
        
        db.commit()
        db.refresh(rec)

        # Also update NDTTest table
        if method:
            test = db.query(NDTTest).filter(NDTTest.final_id == ndt.final_id, NDTTest.method == method).first()
            if not test:
                test = NDTTest(
                    project_id=ndt.project_id,
                    final_id=ndt.final_id,
                    project_type="structure",
                    method=method,
                    result=result,
                    test_length=ndt.weld_size,
                )
                db.add(test)
            else:
                test.result = result
                test.test_length = ndt.weld_size
        db.commit()

    except Exception as e:
        import traceback
        traceback.print_exc()
        print(f"Error syncing NDT status: {e}")
        # Re-raise the exception so the user knows it failed, or at least log it visibly
        # If we raise here, the NDT Request creation (db_ndt) is already committed above.
        # So the request exists, but status failed. 
        # We should probably let the user know, but returning 500 now would confuse them 
        # (request created but error returned).
        # Better to log and maybe add a warning to response? 
        # For now, printing traceback is better than silent pass.
        pass

    return db_ndt

@router.put("/structure/ndt-requests/{ndt_id}/status")
def update_structure_ndt_status(
    ndt_id: int,
    status_update: dict,
    db: Session = Depends(get_db),
    current_user: UserModel = Depends(require_editor)
):
    ndt = db.query(StructureNDTRequest).filter(StructureNDTRequest.id == ndt_id).first()
    if not ndt:
        raise HTTPException(status_code=404, detail="Structure NDT request not found")
    
    # Check project access
    project = db.query(ProjectModel).filter(ProjectModel.id == ndt.project_id).first()
    ensure_project_access(db, current_user, project.id)
    
    new_status = status_update.get("status")
    # Allow "RFI Raised" as a valid status
    if new_status not in ["pending", "RFI Raised"]:
        raise HTTPException(status_code=400, detail="Invalid status")
    
    ndt.status = new_status
    # Only set ndt_result for approved/rejected statuses
    if new_status == "pending":
        ndt.ndt_result = "pending"
    elif new_status == "RFI Raised":
        ndt.ndt_result = "pending"
    
    db.commit()

    # Synchronize status/test when marking approved/rejected or RFI Raised
    try:
        if new_status in ("pending","RFI Raised") and ndt.final_id:
            rec = db.query(StructureNDTStatusRecord).filter(StructureNDTStatusRecord.final_id == ndt.final_id).first()
            final = db.query(StructureFinalInspection).filter(StructureFinalInspection.id == ndt.final_id).first()
            method = ndt.ndt_type
            
            # Set result based on status
            result = None
            if new_status == "RFI Raised":
                result = "pending"
            elif new_status == "pending":
                result = "pending"
            
            report_no = getattr(ndt, 'ndt_report_no', None) or getattr(rec, 'ndt_report_no', None)
            
            if not rec and final and (getattr(final, 'final_result', '') or '').lower() == 'accepted':
                fitup = db.query(StructureFitUpInspection).filter(StructureFitUpInspection.id == final.fitup_id).first()
                rec = StructureNDTStatusRecord(
                    project_id=final.project_id,
                    final_id=final.id,
                    structure_category=(getattr(fitup, 'structure_category', None) or getattr(final, 'structure_category', None)),
                    page_no=(getattr(fitup, 'page_no', None) or getattr(final, 'page_no', None)),
                    drawing_rev=(getattr(fitup, 'drawing_rev', None) or getattr(final, 'drawing_rev', None)),
                    joint_no=(getattr(fitup, 'joint_no', None) or getattr(final, 'joint_no', None)),
                    weld_type=(getattr(fitup, 'weld_type', None) or getattr(final, 'weld_type', None)),
                    welder_no=final.welder_no,
                    weld_length=ndt.weld_size or final.weld_length,
                    rejected_length=0.0,
                    weld_site=getattr(fitup, 'weld_site', None),
                    thickness=ndt.thickness,
                    ndt_type=(method or None),
                )
                db.add(rec)
                db.commit()
                db.refresh(rec)

            if rec:
                if method:
                    rec.ndt_type = method
                if report_no is not None:
                    rec.ndt_report_no = report_no
                if result:
                    rec.ndt_result = result
                rec.weld_length = ndt.weld_size
                if getattr(ndt, 'welder_no', None):
                    rec.welder_no = ndt.welder_no
            
            if method:
                test = db.query(NDTTest).filter(NDTTest.final_id == ndt.final_id, NDTTest.method == method).first()
                if not test:
                    test = NDTTest(
                        project_id=ndt.project_id,
                        final_id=ndt.final_id,
                        project_type="structure",
                        method=method,
                        result=result,
                        report_no=report_no,
                        test_length=ndt.weld_size,
                    )
                    db.add(test)
                else:
                    if result:  # Only update result if we have a value
                        test.result = result
                    if report_no is not None:
                        test.report_no = report_no
                    test.test_length = ndt.weld_size
            db.commit()
    except Exception:
        pass
    
    return {"message": f"Structure NDT request status updated to {new_status}"}

@router.put("/structure/ndt-requests/{ndt_id}", response_model=StructureNDTRequestSchema)
def update_structure_ndt_request(
    ndt_id: int,
    payload: dict,
    db: Session = Depends(get_db),
    current_user: UserModel = Depends(require_editor)
):
    ndt = db.query(StructureNDTRequest).filter(StructureNDTRequest.id == ndt_id).first()
    if not ndt:
        raise HTTPException(status_code=404, detail="Structure NDT request not found")
    project = db.query(ProjectModel).filter(ProjectModel.id == ndt.project_id).first()
    ensure_project_access(db, current_user, project.id)

    before = _audit_snapshot(ndt)
    update_data = payload if isinstance(payload, dict) else payload.model_dump(exclude_unset=True)
    immutable = {'id', 'project_id', 'created_at'}
    for k in list(update_data.keys()):
        if k in immutable:
            update_data.pop(k, None)
    
    # Validate the report number only when it is actually being changed, so editing
    # other fields does not fail on a legacy free-text value already stored.
    if update_data.get('ndt_report_no') and update_data['ndt_report_no'] != ndt.ndt_report_no:
        report_no = update_data['ndt_report_no']
        if report_no.lower() != 'pending':
            is_valid, error_msg = validate_ndt_report_number(report_no)
            if not is_valid:
                suggestion = suggest_correction(report_no)
                raise HTTPException(
                    status_code=400,
                    detail=f"Invalid NDT report number: {error_msg}" + (f" Suggested format: {suggestion}" if suggestion else "")
                )
    
    # Normalize datetime strings for request_time and test_time
    for dt_field in ("request_time", "test_time"):
        if dt_field in update_data and update_data[dt_field]:
            try:
                val = update_data[dt_field]
                if isinstance(val, str):
                    update_data[dt_field] = datetime.fromisoformat(val.replace("Z", "+00:00"))
            except Exception:
                update_data[dt_field] = None
    # Only re-inherit joint details when linking to a different final_id
    if 'final_id' in update_data and update_data['final_id'] and update_data['final_id'] != ndt.final_id:
        final = db.query(StructureFinalInspection).filter(StructureFinalInspection.id == update_data['final_id']).first()
        if not final:
            raise HTTPException(status_code=404, detail="Structure final inspection not found")
        if final.project_id != ndt.project_id:
            raise HTTPException(status_code=400, detail="Final and NDT request must belong to the same project")
        if (final.final_result or '').lower() != 'accepted':
            raise HTTPException(status_code=400, detail="Only accepted final inspections can be linked")
        fitup = db.query(StructureFitUpInspection).filter(StructureFitUpInspection.id == final.fitup_id).first()
        if fitup:
            ndt.draw_no = getattr(fitup, 'draw_no', ndt.draw_no)
            ndt.structure_category = getattr(fitup, 'structure_category', ndt.structure_category)
            ndt.page_no = getattr(fitup, 'page_no', ndt.page_no)
            ndt.drawing_rev = getattr(fitup, 'drawing_rev', ndt.drawing_rev)
            ndt.joint_no = getattr(fitup, 'joint_no', ndt.joint_no)
            ndt.weld_type = getattr(fitup, 'weld_type', ndt.weld_type)
            ndt.weld_process = getattr(fitup, 'weld_process', ndt.weld_process)
        ndt.welder_no = getattr(final, 'welder_no', ndt.welder_no)
        ndt.weld_size = getattr(final, 'weld_length', ndt.weld_size)
        ndt.inspection_category = getattr(final, 'inspection_category', ndt.inspection_category) or 'type-I'

    before = _audit_snapshot(ndt)
    immutable = {'id', 'project_id', 'created_at'}
    for k, v in update_data.items():
        if k in immutable:
            continue
        setattr(ndt, k, v)
    # If result/report provided, synchronize status record and test
    try:
        method = update_data.get('ndt_type') or ndt.ndt_type
        result = update_data.get('ndt_result')
        if isinstance(result, str):
            rvl = result.strip().lower()
            result = rvl if rvl in ('accepted', 'rejected') else None
        report_no = update_data.get('ndt_report_no') or update_data.get('report_no')
        
        logger.info(f"Updating NDT Request {ndt_id}: Method={method}, Result={result}, Report={report_no}")

        if ndt.final_id and result in ('accepted', 'rejected'):
            # Update Status Record (legacy/summary?)
            rec = db.query(StructureNDTStatusRecord).filter(StructureNDTStatusRecord.final_id == ndt.final_id).first()
            if rec:
                if method:
                    # check if we should overwrite ndt_type? 
                    # If multiple types exist, this might be problematic if StatusRecord is single-row per joint
                    # For now, we update it as per existing logic but log it
                    logger.info(f"Updating StatusRecord {rec.id} type from {rec.ndt_type} to {method}")
                    rec.ndt_type = method
                if report_no is not None:
                    rec.ndt_report_no = report_no
                rec.ndt_result = result
                rec.weld_length = ndt.weld_size
            
            # Upsert NDTTest for (final_id, method)
            if method:
                test = db.query(NDTTest).filter(NDTTest.final_id == ndt.final_id, NDTTest.method == method).first()
                if not test:
                    logger.info(f"Creating new NDTTest for Final {ndt.final_id} / {method} with result {result} and report {report_no}")
                    test = NDTTest(
                        project_id=ndt.project_id,
                        final_id=ndt.final_id,
                        project_type="structure",
                        method=method,
                        result=result,
                        report_no=report_no,
                        test_length=ndt.weld_size,
                    )
                    db.add(test)
                else:
                    logger.info(f"Updating existing NDTTest {test.id} for Final {ndt.final_id} / {method} with result {result} and report {report_no}")
                    test.result = result
                    if report_no is not None:
                        test.report_no = report_no
                    test.test_length = ndt.weld_size
    except Exception as e:
        logger.error(f"Error updating NDTTest/Status: {e}")
    db.commit()
    db.refresh(ndt)
    # Trigger NDT Sync
    if ndt.final_id:
        _trigger_ndt_sync_by_final_id(db, ndt.final_id)
    return ndt

@router.delete("/structure/ndt-requests/{ndt_id}")
def delete_structure_ndt_request(
    ndt_id: int,
    db: Session = Depends(get_db),
    current_user: UserModel = Depends(require_admin)
):
    ndt = db.query(StructureNDTRequest).filter(StructureNDTRequest.id == ndt_id).first()
    if not ndt:
        raise HTTPException(status_code=404, detail="Structure NDT request not found")
    project = db.query(ProjectModel).filter(ProjectModel.id == ndt.project_id).first()
    ensure_project_access(db, current_user, project.id)
    before = _audit_snapshot(ndt)
    db.delete(ndt)
    db.commit()
    try:
        _audit("structure_ndt_request", "delete", current_user, before=before, after=None, record_id=ndt.id, project_id=ndt.project_id)
    except Exception:
        pass
    return {"message": "Structure NDT request deleted"}

# Structure NDT Tests Routes (shared with pipe projects)
@router.get("/structure/ndt-tests", response_model=List[NDTTestSchema])
def get_structure_ndt_tests(
    response: Response,
    skip: int = 0,
    limit: int = Query(1000, ge=1, le=5000),
    sort: Optional[str] = Query(None, description="Comma-separated sort fields; prefix with - for descending"),
    project_id: Optional[int] = Query(None),
    final_id: Optional[int] = Query(None),
    db: Session = Depends(get_db),
    current_user: UserModel = Depends(get_current_user)
):
    query = db.query(NDTTest)
    if project_id:
        project = db.query(ProjectModel).filter(ProjectModel.id == project_id).first()
        if not project:
            raise HTTPException(status_code=404, detail="Project not found")
        ensure_project_access(db, current_user, project.id)
        query = query.filter(NDTTest.project_id == project_id)
    else:
        if current_user.role != 'admin':
            user_project_ids = get_user_project_ids(db, current_user)
            query = query.filter(NDTTest.project_id.in_(user_project_ids))
    if final_id:
        query = query.filter(NDTTest.final_id == final_id)
    return paginate_query(
        query,
        response=response,
        skip=skip,
        limit=min(limit, 500),
        sort=sort,
        sortable={name: getattr(NDTTest, name) for name in (
            "id", "final_id", "method", "result", "test_date", "created_at",
        )},
    )

@router.post("/structure/ndt-tests", response_model=NDTTestSchema)
def create_structure_ndt_test(
    payload: NDTTestCreate,
    db: Session = Depends(get_db),
    current_user: UserModel = Depends(require_editor)
):
    project = db.query(ProjectModel).filter(ProjectModel.id == payload.project_id).first()
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")
    ensure_project_access(db, current_user, payload.project_id)
    final = db.query(StructureFinalInspection).filter(StructureFinalInspection.id == payload.final_id).first()
    if not final:
        raise HTTPException(status_code=404, detail="Structure final inspection not found")
    if final.project_id != payload.project_id:
        raise HTTPException(status_code=400, detail="Final and NDT test must belong to the same project")
    
    # Add project_type for structure projects
    ndt_data = payload.model_dump()
    ndt_data['project_type'] = "structure"
    
    ndt = NDTTest(**ndt_data)
    db.add(ndt)
    db.commit()
    db.refresh(ndt)
    # Trigger NDT Sync
    if ndt.final_id:
        _trigger_ndt_sync_by_final_id(db, ndt.final_id)
    return ndt

@router.put("/structure/ndt-tests/{test_id}", response_model=NDTTestSchema)
def update_structure_ndt_test(
    test_id: int,
    payload: dict,
    db: Session = Depends(get_db),
    current_user: UserModel = Depends(require_editor)
):
    ndt = db.query(NDTTest).filter(NDTTest.id == test_id).first()
    if not ndt:
        raise HTTPException(status_code=404, detail="NDT test not found")
    project = db.query(ProjectModel).filter(ProjectModel.id == ndt.project_id).first()
    ensure_project_access(db, current_user, project.id)
    
    update_data = payload if isinstance(payload, dict) else payload.model_dump(exclude_unset=True)
    
    # Handle datetime conversion for test_date field
    if "test_date" in update_data and update_data["test_date"]:
        try:
            val = update_data["test_date"]
            if isinstance(val, str):
                update_data["test_date"] = datetime.fromisoformat(val.replace("Z", "+00:00"))
        except Exception:
            update_data["test_date"] = None
    
    for k, v in update_data.items():
        setattr(ndt, k, v)
    
    db.commit()
    db.refresh(ndt)
    # Trigger NDT Sync
    if ndt.final_id:
        _trigger_ndt_sync_by_final_id(db, ndt.final_id)
    return ndt

@router.delete("/structure/ndt-tests/{test_id}")
def delete_structure_ndt_test(
    test_id: int,
    db: Session = Depends(get_db),
    current_user: UserModel = Depends(require_admin)
):
    ndt = db.query(NDTTest).filter(NDTTest.id == test_id).first()
    if not ndt:
        raise HTTPException(status_code=404, detail="NDT test not found")
    project = db.query(ProjectModel).filter(ProjectModel.id == ndt.project_id).first()
    ensure_project_access(db, current_user, project.id)
    before = _audit_snapshot(ndt)
    db.delete(ndt)
    db.commit()
    try:
        _audit("ndt_test", "delete", current_user, before=before, after=None, record_id=ndt.id, project_id=ndt.project_id)
    except Exception:
        pass
    # Trigger NDT Sync
    if ndt.final_id:
        _trigger_ndt_sync_by_final_id(db, ndt.final_id)
    return {"message": "NDT test deleted successfully"}

# Structure NDT Status Routes
@router.get("/structure/ndt-status", response_model=List[StructureNDTStatusRecordSchema])
def get_structure_ndt_status(
    project_id: int = Query(...),
    db: Session = Depends(get_db),
    current_user: UserModel = Depends(get_current_user)
):
    """
    Get NDT status for display in the NDT status table for structure projects.
    Only returns records where:
    1. Final inspection is accepted
    2. Corresponding NDT request exists
    3. Joint is valid (has all required joint identifiers)
    This ensures the NDT status table only shows valid joints.
    """
    project = db.query(ProjectModel).filter(ProjectModel.id == project_id).first()
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")
    ensure_project_access(db, current_user, project.id)
    
    # Query NDT status records with joins to validate relationships
    q = db.query(StructureNDTStatusRecord).join(
        StructureFinalInspection, StructureFinalInspection.id == StructureNDTStatusRecord.final_id
    ).outerjoin(
        StructureNDTRequest,
        and_(
            StructureNDTRequest.project_id == StructureNDTStatusRecord.project_id,
            StructureNDTRequest.structure_category == StructureNDTStatusRecord.structure_category,
            StructureNDTRequest.page_no == StructureNDTStatusRecord.page_no,
            StructureNDTRequest.drawing_rev == StructureNDTStatusRecord.drawing_rev,
            StructureNDTRequest.joint_no == StructureNDTStatusRecord.joint_no,
            StructureNDTRequest.ndt_type == StructureNDTStatusRecord.ndt_type
        )
    )
    
    q = q.filter(StructureNDTStatusRecord.project_id == project_id)
    q = q.filter(StructureFinalInspection.final_result.isnot(None))
    q = q.filter(StructureFinalInspection.final_result.ilike('accepted'))
    q = q.filter(StructureNDTRequest.id.isnot(None))  # Only records with corresponding NDT request
    
    # Additional validation: ensure joint has all required identifiers
    q = q.filter(
        StructureNDTStatusRecord.structure_category.isnot(None),
        StructureNDTStatusRecord.page_no.isnot(None),
        StructureNDTStatusRecord.drawing_rev.isnot(None),
        StructureNDTStatusRecord.joint_no.isnot(None),
        StructureNDTStatusRecord.ndt_type.isnot(None)
    )
    
    return q.all()

@router.get("/structure/ndt-status-records", response_model=List[StructureNDTStatusRecordSchema])
def get_structure_ndt_status_records(
    response: Response,
    project_id: int = Query(...),
    skip: int = Query(0, ge=0),
    limit: int = Query(1000, ge=1, le=5000),
    sort: Optional[str] = Query(None, description="Comma-separated sort fields; prefix with - for descending"),
    db: Session = Depends(get_db),
    current_user: UserModel = Depends(get_current_user)
):
    """
    Get NDT status records for a structure project.
    Only returns records where:
    1. Final inspection is accepted
    2. Corresponding NDT request exists
    3. Joint is valid (has all required joint identifiers)
    """
    project = db.query(ProjectModel).filter(ProjectModel.id == project_id).first()
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")
    ensure_project_access(db, current_user, project.id)
    
    # Query NDT status records with joins to validate relationships
    q = db.query(StructureNDTStatusRecord).join(
        StructureFinalInspection, StructureFinalInspection.id == StructureNDTStatusRecord.final_id
    ).outerjoin(
        StructureNDTRequest,
        and_(
            StructureNDTRequest.project_id == StructureNDTStatusRecord.project_id,
            StructureNDTRequest.structure_category == StructureNDTStatusRecord.structure_category,
            StructureNDTRequest.page_no == StructureNDTStatusRecord.page_no,
            StructureNDTRequest.drawing_rev == StructureNDTStatusRecord.drawing_rev,
            StructureNDTRequest.joint_no == StructureNDTStatusRecord.joint_no,
            StructureNDTRequest.ndt_type == StructureNDTStatusRecord.ndt_type
        )
    )
    
    q = q.filter(StructureNDTStatusRecord.project_id == project_id)
    q = q.filter(StructureFinalInspection.final_result.ilike('accepted'))
    q = q.filter(StructureNDTRequest.id.isnot(None))  # Only records with corresponding NDT request
    
    # Additional validation: ensure joint has all required identifiers
    q = q.filter(
        StructureNDTStatusRecord.structure_category.isnot(None),
        StructureNDTStatusRecord.page_no.isnot(None),
        StructureNDTStatusRecord.drawing_rev.isnot(None),
        StructureNDTStatusRecord.joint_no.isnot(None),
        StructureNDTStatusRecord.ndt_type.isnot(None)
    )
    
    return paginate_query(
        q,
        response=response,
        skip=skip,
        limit=limit,
        sort=sort,
        sortable={name: getattr(StructureNDTStatusRecord, name) for name in (
            "id", "final_id", "ndt_type", "ndt_result", "joint_no", "created_at",
        )},
    )

# Structure NDT Requirements Routes
@router.get("/structure/ndt-requirements", response_model=List[dict])
def get_structure_ndt_requirements(
    project_id: int = Query(...),
    db: Session = Depends(get_db),
    current_user: UserModel = Depends(get_current_user)
):
    project = db.query(ProjectModel).filter(ProjectModel.id == project_id).first()
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")
    ensure_project_access(db, current_user, project.id)
    
    requirements = db.query(NDTRequirement).filter(NDTRequirement.project_id == project_id).all()
    return [{"method": req.method, "required": req.required} for req in requirements]

@router.post("/structure/ndt-requirements", response_model=dict)
def create_structure_ndt_requirement(
    payload: dict,
    db: Session = Depends(get_db),
    current_user: UserModel = Depends(require_editor)
):
    project_id = payload.get('project_id')
    project = db.query(ProjectModel).filter(ProjectModel.id == project_id).first()
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")
    ensure_project_access(db, current_user, project_id)

    requirement = NDTRequirement(**payload)
    db.add(requirement)
    db.commit()
    db.refresh(requirement)
    return {"method": requirement.method, "required": requirement.required}

# General Registers (WPS & Welder) — structure-only app exposure
@router.get("/wps-register")
def get_wps_register(
    response: Response,
    skip: int = 0,
    limit: int = Query(1000, ge=1, le=5000),
    sort: Optional[str] = Query(None, description="Comma-separated sort fields; prefix with - for descending"),
    project_id: Optional[int] = Query(None),
    job_trade: Optional[str] = Query(None),
    db: Session = Depends(get_db),
    current_user: UserModel = Depends(get_current_user)
):
    query = db.query(WPSRegister)
    if project_id:
        project = db.query(ProjectModel).filter(ProjectModel.id == project_id).first()
        if not project:
            raise HTTPException(status_code=404, detail="Project not found")
        ensure_project_access(db, current_user, project.id)
        query = query.filter(WPSRegister.project_id == project_id)
    else:
        if current_user.role != 'admin':
            user_project_ids = get_user_project_ids(db, current_user)
            query = query.filter(WPSRegister.project_id.in_(user_project_ids))
    if job_trade:
        query = query.filter(WPSRegister.job_trade.ilike(job_trade.strip()))
    return paginate_query(
        query,
        response=response,
        skip=skip,
        limit=limit,
        sort=sort,
        sortable={name: getattr(WPSRegister, name) for name in (
            "id", "wps_no", "job_trade", "status", "created_at", "updated_at",
        )},
    )

@router.post("/wps-register")
def create_wps_register(
    payload: dict,
    db: Session = Depends(get_db),
    current_user: UserModel = Depends(require_admin)
):
    project = db.query(ProjectModel).filter(ProjectModel.id == payload.get('project_id')).first()
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")
    ensure_project_access(db, current_user, project.id)
    wps = WPSRegister(**payload)
    db.add(wps)
    db.commit()
    db.refresh(wps)
    return wps

@router.post("/wps-register/upload")
@idempotent_route("/api/v1/wps-register/upload")
def upload_wps_register(
    project_id: int = Query(...),
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    current_user: UserModel = Depends(require_admin),
    idempotency_key: Optional[str] = Header(default=None, alias="Idempotency-Key"),
):
    """Import WPS records from CSV/Excel.

    Expected columns match the WPS register table: WPS No, Job Trade, Position,
    Process, Material Group, Thickness Range, Status (optional, defaults to active).
    Rows are upserted by (project_id, wps_no).
    """
    project = db.query(ProjectModel).filter(ProjectModel.id == project_id).first()
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")
    ensure_project_access(db, current_user, project_id)

    payload = prepare_upload(file)
    raw = payload.raw
    records: List[dict] = []
    name = payload.filename.lower()
    if name.endswith('.csv'):
        content = raw.decode('utf-8-sig', errors='ignore')
        if (not content.strip()) or (raw[:2] in (b'\xff\xfe', b'\xfe\xff')):
            try:
                content = raw.decode('utf-16', errors='ignore').lstrip('\ufeff')
            except Exception:
                pass
        sample = content[:1024]
        try:
            dialect = csv.Sniffer().sniff(sample)
            records = list(csv.DictReader(io.StringIO(content), dialect=dialect))
        except Exception:
            try:
                delim = '\t' if '\t' in sample else ','
                records = list(csv.DictReader(io.StringIO(content), delimiter=delim))
            except Exception as e:
                raise HTTPException(status_code=400, detail=f"Failed to parse CSV: {str(e)}")
    elif name.endswith('.xlsx'):
        try:
            df = pd.read_excel(io.BytesIO(raw), engine='openpyxl')
        except ImportError:
            raise HTTPException(status_code=400, detail="Excel parsing requires 'openpyxl' for .xlsx")
        except Exception as e:
            raise HTTPException(status_code=400, detail=f"Failed to parse Excel (.xlsx): {str(e)}")
        records = df.to_dict(orient='records')
    elif name.endswith('.xls'):
        try:
            df = pd.read_excel(io.BytesIO(raw), engine='xlrd')
        except ImportError:
            raise HTTPException(status_code=400, detail="Excel parsing requires 'xlrd' for .xls")
        except Exception as e:
            raise HTTPException(status_code=400, detail=f"Failed to parse Excel (.xls): {str(e)}")
        records = df.to_dict(orient='records')
    else:
        raise HTTPException(status_code=400, detail="Unsupported file format. Use .csv, .xlsx, or .xls")
    enforce_row_limit(records)

    def _norm_key(k: str) -> str:
        s = str(k or '').strip().lower().replace(' ', '_').lstrip('\ufeff')
        s = re.sub(r'[^a-z0-9_]', '', s)
        synonyms = {
            'wps': 'wps_no',
            'wps_no': 'wps_no',
            'wps_number': 'wps_no',
            'wps_no.': 'wps_no',
            'job_trade': 'job_trade',
            'trade': 'job_trade',
            'position': 'position',
            'process': 'process',
            'material_group': 'material_group',
            'material': 'material_group',
            'material_grade': 'material_group',
            'thickness_range': 'thickness_range',
            'thickness': 'thickness_range',
            'thk_range': 'thickness_range',
            'status': 'status',
            'wps_status': 'status',
        }
        return synonyms.get(s, s)

    def _cell_text(value) -> str:
        if value is None:
            return ''
        if isinstance(value, float) and math.isnan(value):
            return ''
        text = str(value).strip()
        return '' if text.lower() in ('nan', 'none') else text

    created_count = 0
    updated_count = 0
    errors: List[str] = []

    # autoflush=False means pending inserts are invisible to per-row queries, so a
    # repeated wps_no in the same file would violate the unique constraint.
    existing_rows = db.query(WPSRegister).filter(
        WPSRegister.project_id == project_id
    ).all()
    by_wps_no = {r.wps_no: r for r in existing_rows}

    for idx, row in enumerate(records, start=2):
        try:
            nrow = {_norm_key(k): v for k, v in (row or {}).items()}
            wps_no = _cell_text(nrow.get('wps_no'))
            if not wps_no:
                raise ValueError('wps_no required')
            # Tolerate repeated header rows from paged/filtered exports.
            if re.sub(r'[^a-z0-9]', '', wps_no.lower()) in ('wpsno', 'wpsnumber'):
                continue

            job_trade = (_cell_text(nrow.get('job_trade')) or 'structure').lower()
            if job_trade not in ('structure', 'pipe'):
                raise ValueError("job_trade must be 'structure' or 'pipe'")

            status = (_cell_text(nrow.get('status')) or 'active').lower()
            if status not in ('active', 'inactive', 'pending', 'expired'):
                status = 'active'

            data = {
                'project_id': project_id,
                'wps_no': wps_no,
                'job_trade': job_trade,
                'position': _cell_text(nrow.get('position')) or None,
                'process': _cell_text(nrow.get('process')) or None,
                'material_group': _cell_text(nrow.get('material_group')) or None,
                'thickness_range': _cell_text(nrow.get('thickness_range')) or None,
                'status': status,
            }

            target = by_wps_no.get(wps_no)
            if target:
                for k, v in data.items():
                    if k not in ('project_id', 'wps_no'):
                        setattr(target, k, v)
                updated_count += 1
            else:
                record = WPSRegister(**data)
                db.add(record)
                by_wps_no[wps_no] = record
                created_count += 1
        except Exception as e:
            errors.append(f"Row {idx}: {str(e)}")

    try:
        db.flush()
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=400, detail="Duplicate WPS number in the uploaded file")
    except Exception as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=f"Failed to save WPS records: {str(e)}")

    return {"created": created_count, "updated": updated_count, "errors": errors or None}

@router.put("/wps-register/{wps_id}")
def update_wps_register(
    wps_id: int,
    payload: dict,
    db: Session = Depends(get_db),
    current_user: UserModel = Depends(require_admin)
):
    wps = db.query(WPSRegister).filter(WPSRegister.id == wps_id).first()
    if not wps:
        raise HTTPException(status_code=404, detail="WPS not found")
    project = db.query(ProjectModel).filter(ProjectModel.id == wps.project_id).first()
    ensure_project_access(db, current_user, project.id)
    for k, v in payload.items():
        setattr(wps, k, v)
    db.commit()
    db.refresh(wps)
    return wps

@router.delete("/wps-register/{wps_id}")
def delete_wps_register(
    wps_id: int,
    db: Session = Depends(get_db),
    current_user: UserModel = Depends(require_admin)
):
    wps = db.query(WPSRegister).filter(WPSRegister.id == wps_id).first()
    if not wps:
        raise HTTPException(status_code=404, detail="WPS not found")
    project = db.query(ProjectModel).filter(ProjectModel.id == wps.project_id).first()
    ensure_project_access(db, current_user, project.id)
    db.delete(wps)
    db.commit()
    return {"message": "WPS deleted successfully"}

def _normalize_weld_part_value(value) -> str:
    if value is None:
        return ''
    if isinstance(value, (list, tuple)):
        value = ','.join(str(v) for v in value)
    return str(value).strip()


def _normalize_welder_key_part(value) -> str:
    return re.sub(r'\s+', ' ', _normalize_weld_part_value(value)).casefold()


def _welder_composite_key(welder_no, weld_process, qualified_position):
    """Uniqueness key for a welder register row: welder no + process + position."""
    return (
        _normalize_welder_key_part(welder_no),
        _normalize_welder_key_part(weld_process),
        _normalize_welder_key_part(qualified_position),
    )


def _welder_duplicate_detail(key) -> str:
    return (
        f"Duplicate welder record: Welder No '{key[0]}' with Process '{key[1]}' "
        f"and Position '{key[2]}' already exists in this project"
    )


@router.get("/welder-register")
def get_welder_register(
    response: Response,
    skip: int = 0,
    limit: int = Query(1000, ge=1, le=5000),
    sort: Optional[str] = Query(None, description="Comma-separated sort fields; prefix with - for descending"),
    project_id: Optional[int] = Query(None),
    qualification: Optional[str] = Query(None),
    status: Optional[str] = Query(None),
    db: Session = Depends(get_db),
    current_user: UserModel = Depends(get_current_user)
):
    query = db.query(WelderRegister)
    if project_id:
        project = db.query(ProjectModel).filter(ProjectModel.id == project_id).first()
        if not project:
            raise HTTPException(status_code=404, detail="Project not found")
        ensure_project_access(db, current_user, project.id)
        query = query.filter(WelderRegister.project_id == project_id)
    else:
        if current_user.role != 'admin':
            user_project_ids = get_user_project_ids(db, current_user)
            query = query.filter(WelderRegister.project_id.in_(user_project_ids))
    if qualification:
        query = query.filter(WelderRegister.qualification.ilike(qualification.strip()))
    if status:
        query = query.filter(WelderRegister.status.ilike(status.strip()))
    return paginate_query(
        query,
        response=response,
        skip=skip,
        limit=limit,
        sort=sort,
        sortable={name: getattr(WelderRegister, name) for name in (
            "id", "welder_no", "qualification", "status", "created_at", "updated_at",
        )},
    )

@router.post("/welder-register")
def create_welder_register(
    payload: dict,
    db: Session = Depends(get_db),
    current_user: UserModel = Depends(require_admin)
):
    project = db.query(ProjectModel).filter(ProjectModel.id == payload.get('project_id')).first()
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")
    try:
        pt_date = payload.get('production_test_date')
        if pt_date:
            from datetime import datetime, timedelta
            try:
                base = datetime.fromisoformat(str(pt_date))
            except Exception:
                base = datetime.utcnow()
            month = base.month + 6
            year = base.year + (month - 1) // 12
            month = ((month - 1) % 12) + 1
            day = min(base.day, [31,29 if year%4==0 and (year%100!=0 or year%400==0) else 28,31,30,31,30,31,31,30,31,30,31][month-1])
            new_date = datetime(year, month, day)
            payload['validity'] = f"{new_date.day:02d}/{new_date.month:02d}/{str(new_date.year)[-2:]}"
        if 'production_test_date' in payload:
            payload.pop('production_test_date')
    except Exception:
        pass

    payload['weld_process'] = _normalize_weld_part_value(payload.get('weld_process'))
    payload['qualified_position'] = _normalize_weld_part_value(payload.get('qualified_position'))
    key = _welder_composite_key(
        payload.get('welder_no'), payload.get('weld_process'), payload.get('qualified_position')
    )
    existing = db.query(WelderRegister).filter(WelderRegister.project_id == project.id).all()
    for row in existing:
        if _welder_composite_key(row.welder_no, row.weld_process, row.qualified_position) == key:
            raise HTTPException(status_code=409, detail=_welder_duplicate_detail(key))

    welder = WelderRegister(**payload)
    db.add(welder)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail=_welder_duplicate_detail(key))
    db.refresh(welder)
    return welder

@router.post("/welder-register/upload")
@idempotent_route("/api/v1/welder-register/upload")
def upload_welder_register(
    project_id: int = Query(...),
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    current_user: UserModel = Depends(require_admin),
    idempotency_key: Optional[str] = Header(default=None, alias="Idempotency-Key"),
):
    """Import welder records from CSV/Excel.

    Columns match the welder register table: Welder No, Name, Qualification,
    Material, Thickness Range, Process, Position, Validity, Status (last two optional).
    Rows are upserted by (project_id, welder_no).
    """
    project = db.query(ProjectModel).filter(ProjectModel.id == project_id).first()
    if not project:
        raise HTTPException(status_code=404, detail="Project not found")
    ensure_project_access(db, current_user, project_id)

    payload = prepare_upload(file)
    raw = payload.raw
    records: List[dict] = []
    name = payload.filename.lower()
    if name.endswith('.csv'):
        content = raw.decode('utf-8-sig', errors='ignore')
        if (not content.strip()) or (raw[:2] in (b'\xff\xfe', b'\xfe\xff')):
            try:
                content = raw.decode('utf-16', errors='ignore').lstrip('\ufeff')
            except Exception:
                pass
        sample = content[:1024]
        try:
            dialect = csv.Sniffer().sniff(sample)
            records = list(csv.DictReader(io.StringIO(content), dialect=dialect))
        except Exception:
            try:
                delim = '\t' if '\t' in sample else ','
                records = list(csv.DictReader(io.StringIO(content), delimiter=delim))
            except Exception as e:
                raise HTTPException(status_code=400, detail=f"Failed to parse CSV: {str(e)}")
    elif name.endswith('.xlsx'):
        try:
            df = pd.read_excel(io.BytesIO(raw), engine='openpyxl')
        except ImportError:
            raise HTTPException(status_code=400, detail="Excel parsing requires 'openpyxl' for .xlsx")
        except Exception as e:
            raise HTTPException(status_code=400, detail=f"Failed to parse Excel (.xlsx): {str(e)}")
        records = df.to_dict(orient='records')
    elif name.endswith('.xls'):
        try:
            df = pd.read_excel(io.BytesIO(raw), engine='xlrd')
        except ImportError:
            raise HTTPException(status_code=400, detail="Excel parsing requires 'xlrd' for .xls")
        except Exception as e:
            raise HTTPException(status_code=400, detail=f"Failed to parse Excel (.xls): {str(e)}")
        records = df.to_dict(orient='records')
    else:
        raise HTTPException(status_code=400, detail="Unsupported file format. Use .csv, .xlsx, or .xls")
    enforce_row_limit(records)

    def _norm_key(k: str) -> str:
        s = str(k or '').strip().lower().replace(' ', '_').lstrip('\ufeff')
        s = re.sub(r'[^a-z0-9_]', '', s)
        synonyms = {
            'welder_no': 'welder_no',
            'welder_number': 'welder_no',
            'welder': 'welder_no',
            'name': 'welder_name',
            'welder_name': 'welder_name',
            'qualification': 'qualification',
            'material': 'qualified_material',
            'qualified_material': 'qualified_material',
            'material_group': 'qualified_material',
            'thickness_range': 'thickness_range',
            'thickness': 'thickness_range',
            'process': 'weld_process',
            'weld_process': 'weld_process',
            'position': 'qualified_position',
            'qualified_position': 'qualified_position',
            'validity': 'validity',
            'status': 'status',
            'welder_status': 'status',
        }
        return synonyms.get(s, s)

    def _cell_text(value) -> str:
        if value is None:
            return ''
        if isinstance(value, float):
            if math.isnan(value):
                return ''
            if value.is_integer():
                return str(int(value))
        text = str(value).strip()
        return '' if text.lower() in ('nan', 'none') else text

    created_count = 0
    updated_count = 0
    errors: List[str] = []

    # autoflush=False means pending inserts are invisible to per-row queries, so rows
    # added earlier in this file must be tracked locally. A welder may appear more than
    # once with different process/position; the composite key is what is unique.
    existing_rows = db.query(WelderRegister).filter(
        WelderRegister.project_id == project_id
    ).all()
    by_key = {
        _welder_composite_key(w.welder_no, w.weld_process, w.qualified_position): w
        for w in existing_rows
    }

    for idx, row in enumerate(records, start=2):
        try:
            nrow = {_norm_key(k): v for k, v in (row or {}).items()}
            welder_no = _cell_text(nrow.get('welder_no'))
            if not welder_no:
                raise ValueError('welder_no required')
            # Tolerate repeated header rows from paged/filtered exports.
            if re.sub(r'[^a-z0-9]', '', welder_no.lower()) in ('welderno', 'weldernumber'):
                continue

            status = (_cell_text(nrow.get('status')) or 'active').lower()
            if status not in ('active', 'inactive', 'invalid', 'expired'):
                status = 'active'

            data = {
                'project_id': project_id,
                'welder_no': welder_no,
                'welder_name': _cell_text(nrow.get('welder_name')) or None,
                'qualification': _cell_text(nrow.get('qualification')) or None,
                'qualified_material': _cell_text(nrow.get('qualified_material')) or None,
                'thickness_range': _cell_text(nrow.get('thickness_range')) or None,
                'weld_process': _cell_text(nrow.get('weld_process')),
                'qualified_position': _cell_text(nrow.get('qualified_position')),
                'validity': _cell_text(nrow.get('validity')) or None,
                'status': status,
            }

            key = _welder_composite_key(
                data['welder_no'], data['weld_process'], data['qualified_position']
            )
            target = by_key.get(key)
            if target:
                for k, v in data.items():
                    if k not in ('project_id', 'welder_no'):
                        setattr(target, k, v)
                updated_count += 1
            else:
                record = WelderRegister(**data)
                db.add(record)
                by_key[key] = record
                created_count += 1
        except Exception as e:
            errors.append(f"Row {idx}: {str(e)}")

    try:
        db.flush()
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=400, detail="Duplicate welder record in the uploaded file")
    except Exception as e:
        db.rollback()
        raise HTTPException(status_code=400, detail=f"Failed to save welder records: {str(e)}")

    return {"created": created_count, "updated": updated_count, "errors": errors or None}

@router.put("/welder-register/{welder_id}")
def update_welder_register(
    welder_id: int,
    payload: dict,
    db: Session = Depends(get_db),
    current_user: UserModel = Depends(require_admin)
):
    welder = db.query(WelderRegister).filter(WelderRegister.id == welder_id).first()
    if not welder:
        raise HTTPException(status_code=404, detail="Welder not found")
    project = db.query(ProjectModel).filter(ProjectModel.id == welder.project_id).first()
    ensure_project_access(db, current_user, project.id)
    try:
        pt_date = payload.get('production_test_date')
        if pt_date:
            from datetime import datetime
            try:
                base = datetime.fromisoformat(str(pt_date))
            except Exception:
                base = datetime.utcnow()
            month = base.month + 6
            year = base.year + (month - 1) // 12
            month = ((month - 1) % 12) + 1
            day = min(base.day, [31,29 if year%4==0 and (year%100!=0 or year%400==0) else 28,31,30,31,30,31,31,30,31,30,31][month-1])
            new_date = datetime(year, month, day)
            payload['validity'] = f"{new_date.day:02d}/{new_date.month:02d}/{str(new_date.year)[-2:]}"
        if 'production_test_date' in payload:
            payload.pop('production_test_date')
    except Exception:
        pass
    for k, v in payload.items():
        if k in ('welder_no', 'weld_process', 'qualified_position'):
            setattr(welder, k, _normalize_weld_part_value(v))
        else:
            setattr(welder, k, v)
    key = _welder_composite_key(welder.welder_no, welder.weld_process, welder.qualified_position)
    siblings = db.query(WelderRegister).filter(
        WelderRegister.project_id == welder.project_id,
        WelderRegister.id != welder.id
    ).all()
    for row in siblings:
        if _welder_composite_key(row.welder_no, row.weld_process, row.qualified_position) == key:
            db.rollback()
            raise HTTPException(status_code=409, detail=_welder_duplicate_detail(key))
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail=_welder_duplicate_detail(key))
    db.refresh(welder)
    return welder

@router.delete("/welder-register/{welder_id}")
def delete_welder_register(
    welder_id: int,
    db: Session = Depends(get_db),
    current_user: UserModel = Depends(require_admin)
):
    welder = db.query(WelderRegister).filter(WelderRegister.id == welder_id).first()
    if not welder:
        raise HTTPException(status_code=404, detail="Welder not found")
    project = db.query(ProjectModel).filter(ProjectModel.id == welder.project_id).first()
    ensure_project_access(db, current_user, project.id)
    db.delete(welder)
    db.commit()
    return {"message": "Welder deleted successfully"}

@router.get("/templates/structure-material.xlsx")
def download_structure_material_excel_template(
    current_user: UserModel = Depends(get_current_user)
):
    try:
        # Use exactly the 9 requested columns
        headers = [
            'Block no', 
            'Drawing No', 
            'Piece Mark No', 
            'Material Type', 
            'Grade', 
            'Thickness', 
            'Heat No', 
            'Material Report No', 
            'Structure Categor'
        ]
        sample_rows = [
            ['BLK001', 'DRW-001', 'PM-001', 'Plate', 'A36', '10MM', 'HT-001', 'MR-001', 'type-i'],
            ['BLK002', 'DRW-002', 'PM-002', 'Plate', 'A36', '12MM', 'HT-002', 'MR-002', 'type-ii'],
            ['BLK003', 'DRW-003', 'PM-003', 'Plate', 'A36', '15MM', 'HT-003', 'MR-003', 'Special'],
        ]
        import pandas as pd
        buf = io.BytesIO()
        df = pd.DataFrame(sample_rows, columns=headers)
        try:
            df.to_excel(buf, index=False)
            buf.seek(0)
            return StreamingResponse(
                buf,
                media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                headers={"Content-Disposition": "attachment; filename=structure_material_template.xlsx"}
            )
        except Exception:
            # Fallback to CSV if Excel writer is not available
            buf = io.StringIO()
            df.to_csv(buf, index=False)
            return PlainTextResponse(
                buf.getvalue(),
                status_code=200,
                headers={"Content-Disposition": "attachment; filename=structure_material_template.csv"}
            )
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to generate template: {str(e)}")

@router.post("/structure/ndt-status-records/ensure", response_model=StructureNDTStatusRecordSchema)
def ensure_structure_ndt_status_record(
    final_id: int,
    db: Session = Depends(get_db),
    current_user: UserModel = Depends(require_editor)
):
    """
    Ensure an NDT Status Record exists for the given final_id.
    If it exists, return it. If not, create it from Final Inspection data.
    """
    try:
        # Check if exists
        rec = db.query(StructureNDTStatusRecord).filter(StructureNDTStatusRecord.final_id == final_id).first()
        if rec:
            ensure_project_access(db, current_user, rec.project_id)
            return rec

        # Fetch Final Inspection
        final = db.query(StructureFinalInspection).filter(StructureFinalInspection.id == final_id).first()
        if not final:
            raise HTTPException(status_code=404, detail="Structure Final Inspection not found")
        ensure_project_access(db, current_user, final.project_id)

        # Try to get fitup details for additional information
        fitup = None
        if final.fitup_id:
            fitup = db.query(StructureFitUpInspection).filter(StructureFitUpInspection.id == final.fitup_id).first()
        
        # Create new record with safe defaults for missing fields
        new_rec = StructureNDTStatusRecord(
            project_id=final.project_id,
            final_id=final.id,
            block_no=getattr(final, 'block_no', None),
            draw_no=getattr(final, 'draw_no', None),
            joint_no=getattr(final, 'joint_no', None),
            structure_category=getattr(final, 'structure_category', None),
            page_no=getattr(final, 'page_no', None),
            # Try to get drawing_rev from fitup if available
            drawing_rev=getattr(fitup, 'drawing_rev', None) if fitup else None,
            # Calculate thickness from fitup
            thickness=(fitup.master_joint.thickness if fitup and fitup.master_joint else (fitup.part1_thickness or fitup.part2_thickness) if fitup else None),
            weld_type=getattr(final, 'weld_type', None),
            welder_no=getattr(final, 'welder_no', None),
            # Use weld_length from final if available, otherwise None
            weld_length=getattr(final, 'weld_length', None),
            weld_site=getattr(final, 'weld_site', None),
            ndt_type=getattr(final, 'ndt_type', None),
            ndt_report_no=getattr(final, 'final_report_no', None),
            ndt_result=getattr(final, 'final_result', None),
            rejected_length=0.0,
            # Set test_length to weld_length if available
            test_length=getattr(final, 'weld_length', None)
        )
        
        # If we have fitup, try to get additional fields
        if fitup:
            if not new_rec.block_no and getattr(fitup, 'block_no', None):
                new_rec.block_no = fitup.block_no
            if not new_rec.draw_no and getattr(fitup, 'draw_no', None):
                new_rec.draw_no = fitup.draw_no
            if not new_rec.structure_category and getattr(fitup, 'structure_category', None):
                new_rec.structure_category = fitup.structure_category
            if not new_rec.page_no and getattr(fitup, 'page_no', None):
                new_rec.page_no = fitup.page_no
            if not new_rec.drawing_rev and getattr(fitup, 'drawing_rev', None):
                new_rec.drawing_rev = fitup.drawing_rev
            if not new_rec.weld_site and getattr(fitup, 'weld_site', None):
                new_rec.weld_site = fitup.weld_site
        
        db.add(new_rec)
        db.commit()
        db.refresh(new_rec)
        return new_rec
        
    except HTTPException:
        raise
    except Exception as e:
        print(f"Error ensuring NDT status record: {e}")
        # Provide more specific error message
        error_detail = f"Failed to create NDT status record: {str(e)}"
        if "NOT NULL constraint" in str(e):
            error_detail = "Missing required fields to create NDT status record. Please ensure the final inspection has all required joint information."
        elif "foreign key constraint" in str(e):
            error_detail = "Invalid final inspection reference."
        raise HTTPException(status_code=500, detail=error_detail)

@router.put("/structure/ndt-status-records/{record_id}", response_model=StructureNDTStatusRecordSchema)
def update_structure_ndt_status_record(
    record_id: int,
    payload: dict,
    db: Session = Depends(get_db),
    current_user: UserModel = Depends(require_editor)
):
    try:
        rec = db.query(StructureNDTStatusRecord).filter(StructureNDTStatusRecord.id == record_id).first()
        if not rec:
            raise HTTPException(status_code=404, detail="Record not found")
            
        project = db.query(ProjectModel).filter(ProjectModel.id == rec.project_id).first()
        ensure_project_access(db, current_user, project.id)
        
        # Validate the report number only when it is actually being changed, so editing
        # other fields does not fail on a legacy free-text value already stored.
        if payload.get('ndt_report_no') and payload['ndt_report_no'] != rec.ndt_report_no:
            report_no = payload['ndt_report_no']
            if report_no.lower() != 'pending':
                is_valid, error_msg = validate_ndt_report_number(report_no)
                if not is_valid:
                    suggestion = suggest_correction(report_no)
                    raise HTTPException(
                        status_code=400,
                        detail=f"Invalid NDT report number: {error_msg}" + (f" Suggested format: {suggestion}" if suggestion else "")
                    )
            
        # Update fields
        for key, value in payload.items():
            if hasattr(rec, key):
                # Skip updating ID or other sensitive fields if they happen to be in payload
                if key in ['id', 'project_id', 'final_id', 'created_at', 'updated_at']:
                    continue
                setattr(rec, key, value)
                
        db.commit()
        db.refresh(rec)
        
        # Sync with NDT Test
        if rec.ndt_type:
            test = db.query(NDTTest).filter(NDTTest.final_id == rec.final_id, NDTTest.method == rec.ndt_type).first()
            if test:
                if 'ndt_result' in payload:
                    test.result = payload['ndt_result']
                if 'ndt_report_no' in payload:
                    test.report_no = payload['ndt_report_no']
                if 'test_length' in payload:
                    test.test_length = payload['test_length']
                db.commit()
                
        # Sync with NDT Request
        if rec.ndt_type:
            req = db.query(StructureNDTRequest).filter(
                StructureNDTRequest.final_id == rec.final_id, 
                StructureNDTRequest.ndt_type == rec.ndt_type
            ).first()
            if req:
                if 'ndt_result' in payload:
                    req.ndt_result = payload['ndt_result']
                if 'ndt_report_no' in payload:
                    req.ndt_report_no = payload['ndt_report_no']
                if 'test_length' in payload:
                    req.weld_size = payload['test_length']
                db.commit()
                
        return rec
    except HTTPException:
        raise
    except Exception as e:
        db.rollback()
        import traceback
        traceback.print_exc()
        print(f"ERROR updating NDT status record: {str(e)}")
        raise HTTPException(status_code=500, detail=f"Internal Server Error: {str(e)}")

@router.delete("/structure/ndt-status-records/{record_id}")
def delete_structure_ndt_status_record(
    record_id: int,
    db: Session = Depends(get_db),
    current_user: UserModel = Depends(require_admin)
):
    rec = db.query(StructureNDTStatusRecord).filter(StructureNDTStatusRecord.id == record_id).first()
    if not rec:
        raise HTTPException(status_code=404, detail="Record not found")
        
    project = db.query(ProjectModel).filter(ProjectModel.id == rec.project_id).first()
    ensure_project_access(db, current_user, project.id)
        
    # Also delete corresponding NDT tests
    if rec.ndt_type:
        db.query(NDTTest).filter(NDTTest.final_id == rec.final_id, NDTTest.method == rec.ndt_type).delete()
        
    db.delete(rec)
    db.commit()
    return {"message": "Record deleted"}


# Bulk Operations for Final Inspections
@router.post("/structure/final-inspection/bulk-from-fitup")
def bulk_create_final_inspections_from_fitup(
    fitup_ids: List[int] = Body(..., description="List of fit-up IDs to create final inspections from"),
    db: Session = Depends(get_db),
    current_user: UserModel = Depends(require_editor)
):
    """
    Create final inspections from multiple fit-up records.
    Only fit-up records with "accepted" status will be processed.
    """
    if not fitup_ids:
        raise HTTPException(status_code=400, detail="No fit-up IDs provided")
    
    created_count = 0
    skipped_count = 0
    errors = []
    created_finals = []
    
    for fitup_id in fitup_ids:
        try:
            # Get fit-up record
            fitup = db.query(StructureFitUpInspection).filter(StructureFitUpInspection.id == fitup_id).first()
            if not fitup:
                errors.append(f"Fit-up ID {fitup_id}: Not found")
                skipped_count += 1
                continue
            
            # Check project access
            project = db.query(ProjectModel).filter(ProjectModel.id == fitup.project_id).first()
            if not user_can_access_project(db, current_user, project.id if project else None):
                errors.append(f"Fit-up ID {fitup_id}: Not authorized to access this project")
                skipped_count += 1
                continue
            
            # Check if fit-up is accepted
            if (fitup.fit_up_result or '').lower() != 'accepted':
                errors.append(f"Fit-up ID {fitup_id}: Fit-up must have 'accepted' status")
                skipped_count += 1
                continue
            
            # Check if final already exists for this fit-up
            existing_final = db.query(StructureFinalInspection).filter(
                StructureFinalInspection.fitup_id == fitup_id
            ).first()
            
            if existing_final:
                errors.append(f"Fit-up ID {fitup_id}: Final inspection already exists (ID: {existing_final.id})")
                skipped_count += 1
                continue
            
            # Create final inspection from fit-up data
            # Use getattr with default None to handle missing attributes gracefully
            final_data = {
                'project_id': fitup.project_id,
                'fitup_id': fitup.id,
                'block_no': getattr(fitup, 'block_no', None),
                'draw_no': getattr(fitup, 'draw_no', None),
                'structure_category': getattr(fitup, 'structure_category', None),
                'page_no': getattr(fitup, 'page_no', None),
                'joint_no': getattr(fitup, 'joint_no', None),
                'weld_type': getattr(fitup, 'weld_type', None),
                'weld_length': getattr(fitup, 'weld_length', None),
                'weld_site': getattr(fitup, 'weld_site', None),
                'inspection_category': getattr(fitup, 'inspection_category', None),
                'final_result': 'pending',  # Default to pending
                # Leave empty for later filling
                'welder_no': None,
                'wps_no': None,
                'final_date': None,
                'final_report_no': None,
                'ndt_type': None,
            }
            
            # Create final inspection
            final = StructureFinalInspection(**final_data)
            db.add(final)
            db.commit()
            db.refresh(final)
            
            created_finals.append(final)
            created_count += 1
            
        except Exception as e:
            db.rollback()
            errors.append(f"Fit-up ID {fitup_id}: {str(e)}")
            skipped_count += 1
    
    return {
        "message": f"Created {created_count} final inspections, skipped {skipped_count}",
        "created_count": created_count,
        "skipped_count": skipped_count,
        "created_finals": created_finals,
        "errors": errors if errors else None
    }
