from datetime import datetime, timezone
from typing import List, Optional
from fastapi import APIRouter, HTTPException, Query, status
from automation_service.repository.sqlite_jobs import (
    CronJobCreate,
    CronJobRecord,
    CronJobUpdate,
    JobCheckpointRecord,
    job_runner,
    jobs_repo,
)

router = APIRouter(prefix="/api/v1/jobs", tags=["jobs"])


@router.get("", response_model=List[CronJobRecord], summary="List persistent cron jobs")
def list_jobs(enabled_only: bool = Query(default=False)) -> List[CronJobRecord]:
    return jobs_repo.list_jobs(enabled_only=enabled_only)


@router.post("", response_model=CronJobRecord, status_code=status.HTTP_201_CREATED, summary="Create a persistent cron job")
def create_job(req: CronJobCreate) -> CronJobRecord:
    try:
        return jobs_repo.create_job(req)
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))


@router.get("/checkpoints", response_model=List[JobCheckpointRecord], summary="List idempotent job execution checkpoints")
def list_checkpoints(
    job_id: Optional[str] = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
) -> List[JobCheckpointRecord]:
    return jobs_repo.list_checkpoints(job_id=job_id, limit=limit)


@router.patch("/{job_id}", response_model=CronJobRecord, summary="Update or pause/resume a cron job")
def update_job(job_id: str, patch: CronJobUpdate) -> CronJobRecord:
    try:
        updated = jobs_repo.update_job(job_id, patch)
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))
    if not updated:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Job '{job_id}' not found")
    return updated


@router.delete("/{job_id}", summary="Delete a cron job")
def delete_job(job_id: str):
    if not jobs_repo.delete_job(job_id):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Job '{job_id}' not found")
    return {"deleted": job_id}


@router.post("/{job_id}/run-now", response_model=Optional[JobCheckpointRecord], summary="Trigger a cron job immediately")
def run_job_now(job_id: str) -> Optional[JobCheckpointRecord]:
    job = jobs_repo.get_job(job_id)
    if not job:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Job '{job_id}' not found")
    win = f"manual-{datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%S.%f')}"
    return job_runner.run_job(job, window_ts=win)
