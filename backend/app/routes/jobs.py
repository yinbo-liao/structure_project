"""Background job API (REL-001): submit, list and poll durable jobs."""
from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.auth import (
    ensure_project_access,
    get_current_user,
    user_role_value,
)
from app.database import get_db
from app.models import BackgroundJob, Project as ProjectModel, User as UserModel
from app.services.job_service import JOB_KINDS, serialize_job, submit_job
from app.utils.pagination import paginate_query

router = APIRouter()


class JobCreate(BaseModel):
    project_id: int
    kind: str
    payload: dict = {}


def _job_for_user(db: Session, job_id: int, current_user: UserModel) -> BackgroundJob:
    job = db.query(BackgroundJob).filter(BackgroundJob.id == job_id).first()
    if job is None:
        raise HTTPException(status_code=404, detail="Job not found")
    project = db.query(ProjectModel).filter(ProjectModel.id == job.project_id).first()
    if project is None:
        raise HTTPException(status_code=404, detail="Project not found")
    ensure_project_access(db, current_user, project.id)
    if job.user_id != current_user.id and user_role_value(current_user) != "admin":
        raise HTTPException(status_code=403, detail="Not allowed to view this job")
    return job


@router.post("/jobs")
def create_job(
    payload: JobCreate,
    db: Session = Depends(get_db),
    current_user: UserModel = Depends(get_current_user),
):
    project = db.query(ProjectModel).filter(ProjectModel.id == payload.project_id).first()
    if project is None:
        raise HTTPException(status_code=404, detail="Project not found")
    ensure_project_access(db, current_user, project.id)
    if payload.kind not in JOB_KINDS:
        raise HTTPException(
            status_code=422,
            detail=f"Unsupported job kind {payload.kind!r}. Allowed: {', '.join(sorted(JOB_KINDS))}.",
        )
    job = submit_job(db, current_user, payload.project_id, payload.kind, payload.payload)
    return JSONResponse(status_code=202, content=serialize_job(job))


@router.get("/jobs")
def list_jobs(
    response: Response,
    project_id: Optional[int] = Query(None),
    status: Optional[str] = Query(None),
    skip: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=500),
    sort: Optional[str] = Query(None),
    db: Session = Depends(get_db),
    current_user: UserModel = Depends(get_current_user),
):
    query = db.query(BackgroundJob)
    if project_id is not None:
        project = db.query(ProjectModel).filter(ProjectModel.id == project_id).first()
        if project is None:
            raise HTTPException(status_code=404, detail="Project not found")
        ensure_project_access(db, current_user, project.id)
        query = query.filter(BackgroundJob.project_id == project_id)
    elif user_role_value(current_user) != "admin":
        query = query.filter(BackgroundJob.user_id == current_user.id)
    if status:
        query = query.filter(BackgroundJob.status == status)
    jobs = paginate_query(
        query,
        response=response,
        skip=skip,
        limit=limit,
        sort=sort,
        sortable={name: getattr(BackgroundJob, name) for name in (
            "id", "project_id", "user_id", "kind", "status", "progress",
            "created_at", "started_at", "finished_at",
        )},
    )
    return [serialize_job(job) for job in jobs]


@router.get("/jobs/{job_id}")
def get_job(
    job_id: int,
    db: Session = Depends(get_db),
    current_user: UserModel = Depends(get_current_user),
):
    return serialize_job(_job_for_user(db, job_id, current_user))
