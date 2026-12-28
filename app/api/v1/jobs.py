from datetime import datetime, timezone
import uuid
from uuid import UUID  

from fastapi import APIRouter, Depends, HTTPException, Response, status 
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_api_key_user, get_current_user
from app.core.database import get_db
from app.models.chronos import DeliveryLog, Endpoint, Job, User
from app.schemas.job import DeliveryLogResponse, JobCreate, JobResponse

router = APIRouter(prefix="/jobs", tags=["Jobs"])

@router.post("", response_model=JobResponse, status_code=status.HTTP_202_ACCEPTED)
async def ingest_job(
    payload: JobCreate,
    response: Response,
    api_user: User = Depends(get_api_key_user),
    db: AsyncSession = Depends(get_db),
) -> Job:
    """Ingest a new webhook job via X-API-KEY for immediate or scheduled delivery."""
    endpoint = await db.scalar(
        select(Endpoint).where(
            Endpoint.id == payload.endpoint_id,
            Endpoint.user_id == api_user.id,
        )
    )
    if endpoint is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Target endpoint not Found."
        )
    if not endpoint.is_active:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Target endpoint is currently disabled." 
        )
    #2. Enforce idempotency key if an idempotency key is provided 
    if payload.idempotency_key:
        existing_job = await db.scalar(
            select(Job).where(
                Job.endpoint_id == endpoint.id,
                Job.idempotency_key == payload.idempotency_key,
            )
        )
        if existing_job is not None:
            if existing_job.payload != payload.payload:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="Idempotency key already used with a different payload.",
                )
            response.status_code = status.HTTP_200_OK
            return existing_job


    #3 Enqueue the job into Postgres (202 Accepted)
    run_time = payload.scheduled_at or datetime.now(timezone.utc)
    job = Job(
        endpoint_id=endpoint.id,
        payload=payload.payload,
        status="PENDING",
        next_run_at=run_time,
        idempotency_key=payload.idempotency_key,
    )
    
    db.add(job)
    await db.commit()
    await db.refresh(job)
    return job 

@router.get("", response_model=list[JobResponse])
async def list_jobs(
    endpoint_id: uuid.UUID | None = None,
    current_user: User = Depends(get_current_user),
    db : AsyncSession = Depends(get_db),
) -> list[Job]:
    """List ingested Jobs acrross all the endpoints owned by the dashboard owners."""
    stmt = (
        select(Job)
        .join(Endpoint, Job.endpoint_id == Endpoint.id )
        .where(Endpoint.user_id == current_user.id)
        .order_by(Job.created_at.desc())
        .limit(50)
    )
    if endpoint_id is not None:
        stmt = stmt.where(Job.endpoint_id == endpoint_id)

    result = await db.scalars(stmt)
    return list(result.all())

async def _get_owned_job(job_id: UUID, current_user: User, db: AsyncSession) -> Job:
    """Fetch a job and verify it belongs to one of the authenticated user's endpoints."""
    stmt = (
        select(Job)
        .join(Endpoint, Job.endpoint_id == Endpoint.id)
        .where(Job.id == job_id, Endpoint.user_id == current_user.id)
    )
    job = await db.scalar(stmt)
    if job is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Job not found",
        )
    return job 

@router.get("/{job_id}/logs", response_model=list[DeliveryLogResponse])
async def list_job_delivery_logs(
    job_id: UUID,
    current_user: User = Depends(get_api_key_user),
    db: AsyncSession = Depends(get_db),
) -> list[DeliveryLog]:
    """Return the chronological delivery attempt audit trail for a job."""
    job = await _get_owned_job(job_id, current_user, db)
    stmt = (
        select(DeliveryLog)
        .where(DeliveryLog.job_id == job.id)
        .order_by(DeliveryLog.attempt_number.asc())
    )
    result = await db.scalars(stmt)
    return list(result.all())

@router.post("/{job_id}/retry", response_model=JobResponse, status_code=status.HTTP_202_ACCEPTED)
async def retry_job(
    job_id: UUID,
    force: bool = False,
    current_user: User = Depends(get_api_key_user),
    db: AsyncSession = Depends(get_db),
) -> Job:
    """Re-enqueue a DEAD or FAILED job for immediate delivery."""
    job = await _get_owned_job(job_id, current_user, db)

    if job.status in {"PENDING", "RUNNING"}:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Cannot retry job while status is {job.status}",
        )

    if job.status == "SUCCEEDED" and not force:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Job already succeeded. Pass ?force=true to explicitly replay it.",
        )

    job.status = "PENDING"
    job.attempt_count = 0
    job.next_run_at = datetime.now(timezone.utc)

    await db.commit()
    await db.refresh(job)
    return job 
    