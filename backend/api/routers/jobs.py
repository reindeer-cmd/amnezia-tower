"""Background job inspection routes."""
from __future__ import annotations

from fastapi import APIRouter, Depends, Query

from ...application.jobs import JobService
from ...domain.models import JobEnvelope, JobListEnvelope, JobLogListEnvelope
from ..dependencies import get_job_service

router = APIRouter(prefix="/api/jobs", tags=["jobs"])


@router.get("", response_model=JobListEnvelope)
def list_jobs(
    limit: int = Query(30),
    jobs: JobService = Depends(get_job_service),
) -> dict:
    bounded = max(1, min(int(limit), 200))
    return {"jobs": jobs.list_jobs(bounded)}


@router.get("/{job_id}", response_model=JobEnvelope)
def get_job(job_id: int, jobs: JobService = Depends(get_job_service)) -> dict:
    return {"job": jobs.get_job(job_id, include_result=True)}


@router.get("/{job_id}/logs", response_model=JobLogListEnvelope)
def get_job_logs(
    job_id: int,
    limit: int = Query(500),
    jobs: JobService = Depends(get_job_service),
) -> dict:
    return {"logs": jobs.get_job_logs(job_id, limit=max(1, min(int(limit), 2000)))}
