"""Durable background job service for REL-001 (opt-in via ASYNC_JOBS=true).

Jobs are persisted in ``background_jobs`` and executed by a bounded
ThreadPoolExecutor. Existing synchronous behavior is the default when
``ASYNC_JOBS`` is false, so all existing tests/clients keep their contract.
"""
from __future__ import annotations

import logging
import os
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from typing import Any, Dict, Optional

from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.database import SessionLocal
from app.models import BackgroundJob, Project as ProjectModel, User as UserModel

logger = logging.getLogger(__name__)

JOB_KINDS = {"ai_assistant_chat", "ndt_sync_project"}
_TERMINAL = {"succeeded", "failed", "partial"}


def async_jobs_enabled() -> bool:
    return os.getenv("ASYNC_JOBS", "false").strip().lower() in {"1", "true", "yes", "on"}


def _max_workers() -> int:
    try:
        return max(1, int(os.getenv("JOB_MAX_WORKERS", "2")))
    except ValueError:
        return 2


_executor = ThreadPoolExecutor(max_workers=_max_workers(), thread_name_prefix="mpdms-job")


def _iso(value) -> Optional[str]:
    if value is None:
        return None
    try:
        return value.isoformat()
    except Exception:
        return str(value)


def serialize_job(job: BackgroundJob) -> Dict[str, Any]:
    return {
        "id": job.id,
        "project_id": job.project_id,
        "user_id": job.user_id,
        "kind": job.kind,
        "status": job.status,
        "progress": job.progress,
        "result": job.result,
        "error": job.error_message,
        "created_at": _iso(job.created_at),
        "started_at": _iso(job.started_at),
        "finished_at": _iso(job.finished_at),
        "links": {"self": f"/api/v1/jobs/{job.id}"},
    }


def _run_handler(kind: str, db: Session, job: BackgroundJob) -> Dict[str, Any]:
    payload = job.payload if isinstance(job.payload, dict) else {}
    if kind == "ai_assistant_chat":
        from app.services.assistant_service import AssistantService

        user = db.query(UserModel).filter(UserModel.id == job.user_id).first()
        if user is None:
            raise RuntimeError("job user no longer exists")
        service = AssistantService(db, user, job.project_id)
        return service.chat(payload.get("message", ""), payload.get("conversation_id"))
    if kind == "ndt_sync_project":
        from app.services.ndt_sync_service import NDTSyncService

        result = NDTSyncService(db).sync_project_ndt_data(job.project_id)
        if not result.get("success", False):
            raise RuntimeError(result.get("error") or "NDT sync failed")
        return result
    raise ValueError(f"unsupported job kind: {kind}")


def _execute_job(job_id: int) -> None:
    db = SessionLocal()
    try:
        job = db.query(BackgroundJob).filter(BackgroundJob.id == job_id).first()
        if job is None:
            return
        job.status = "running"
        job.started_at = datetime.now(timezone.utc)
        job.progress = 10
        db.commit()
        try:
            result = _run_handler(job.kind, db, job)
            if not isinstance(result, dict):
                result = {"result": result}
            job = db.query(BackgroundJob).filter(BackgroundJob.id == job_id).first()
            job.result = result
            job.status = "succeeded"
            job.progress = 100
            job.error_message = None
            job.finished_at = datetime.now(timezone.utc)
            db.commit()
        except HTTPException as exc:
            db.rollback()
            job = db.query(BackgroundJob).filter(BackgroundJob.id == job_id).first()
            if job is not None:
                job.status = "failed"
                job.error_message = str(exc.detail)[:500]
                job.finished_at = datetime.now(timezone.utc)
                db.commit()
        except Exception as exc:
            logger.warning("Background job %s failed: %s", job_id, exc)
            db.rollback()
            job = db.query(BackgroundJob).filter(BackgroundJob.id == job_id).first()
            if job is not None:
                job.status = "failed"
                job.error_message = f"{type(exc).__name__}: {str(exc)[:450]}"
                job.finished_at = datetime.now(timezone.utc)
                db.commit()
    except Exception:
        logger.exception("Background job %s runner crashed", job_id)
        db.rollback()
    finally:
        db.close()


def submit_job(
    db: Session,
    user: UserModel,
    project_id: int,
    kind: str,
    payload: Optional[Dict[str, Any]] = None,
) -> BackgroundJob:
    if kind not in JOB_KINDS:
        raise HTTPException(
            status_code=422,
            detail=f"Unsupported job kind {kind!r}. Allowed: {', '.join(sorted(JOB_KINDS))}.",
        )
    project = db.query(ProjectModel).filter(ProjectModel.id == project_id).first()
    if project is None:
        raise HTTPException(status_code=404, detail="Project not found")
    job = BackgroundJob(
        project_id=project_id,
        user_id=user.id,
        kind=kind,
        status="queued",
        progress=0,
        payload=payload or {},
    )
    db.add(job)
    db.commit()
    db.refresh(job)
    job_id = job.id
    _executor.submit(_execute_job, job_id)
    return job


def run_job_now(job_id: int) -> None:
    """Test helper: execute a queued job synchronously in the current process."""
    _execute_job(job_id)
