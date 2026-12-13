import asyncio 
from datetime import datetime, timezone, timedelta
import json 
import logging 
import random
import time 

import httpx
from sqlalchemy import select 
from sqlalchemy.orm import selectinload

from app.core.database import AsyncSessionLocal
from app.core.security import sign_webhook_payload
from app.models.chronos import DeliveryLog, Endpoint, Job

logging.basicConfig(
    level = logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
)
logger = logging.getLogger("chronos.worker")

POLL_INTERVAL_SECONDS = 2.0 
BATCH_SIZE = 10 
REQUEST_TIMEOUT_SECONDS = 10.0

def compute_backoff(attempt: int) -> timedelta:
    """Exponential backoff (2^attempt seconds) with up to 20% jitter"""
    base_seconds = 2 ** attempt
    jitter = random.uniform(0, 0.2 * base_seconds)
    return timedelta(seconds=base_seconds + jitter)

async def claim_due_jobs(batch_size: int = BATCH_SIZE) -> list[Job]:
    """Atomically claim due PENDING/FAILED jobs using FOR UPDATE SKIP LOCKED."""
    now = datetime.now(timezone.utc)
    async with AsyncSessionLocal() as db:
        stmt = (
            select(Job)
            .join(Endpoint, Job.endpoint_id == Endpoint.id)
            .options(selectinload(Job.endpoint))
            .where(
                Job.status.in_(["PENDING", "FAILED "]),
                Job.next_run_at <= now,
                Endpoint.is_active.is_(True),
            )
            .order_by(Job.next_run_at.asc())
            .limit(batch_size)
            .with_for_update(skip_locked=True)
        )
        jobs = list((await db.scalars(stmt)).all())
        for job in jobs:
            job.status = "RUNNING"
        await db.commit()
        return jobs 

async def deliver_job(client: httpx.AsyncClient, job: Job ) -> None:
    """Send a single signed webhook HTTP POST and record the outcome + retry state."""
    raw_body = json.dumps(job.payload, separators=(",", ":"))
    timestamp = int(time.time())
    signature = sign_webhook_payload(job.endpoint.signing_secret, timestamp, raw_body)

    headers = {
        "Content-Type": "application/json",
        "User-Agent": "Chronos-Webhook-Relay/0.1",
        "X-Chronos-Delivery-ID": str(job.id),
        "X-Chronos-Timestamp": str(timestamp),
        "X-Chronos-Signature": signature,
    }

    attempt_num = job.attempt_count + 1
    http_status: str | None = None 
    response_text: str | None = None 
    error_message: str | None = None 
    succeeded = False 

    start_perf = time.perf_counter()
    try: 
        resp = await client.post(
            job.endpoint.target_url,
            content=raw_body,
            headers=headers,
            timeout=REQUEST_TIMEOUT_SECONDS,
        )
        http_status = resp.status_code
        response_text = resp.text[:1000]
        succeeded = 200 <= resp.status_code < 300
        if not succeeded:
            error_message = f"Target returned HTTP {resp.status_code}"
    except httpx.RequestError as exc:
        error_message = f"RequestError: {exc}"[:1000]
    latency_ms = int((time.perf_counter() - start_perf) * 1000)

    async with AsyncSessionLocal() as db:
        db_job = await db.scalar(select(Job).where(Job.id == job.id))
        if db_job is None:
            return

        db_job.attempt_count = attempt_num
        if succeeded:
            db_job.status = "SUCCEEDED"
            logger.info("Job %s succeeded (HTTP %s in %sms)", db_job.id, http_status, latency_ms)
        elif attempt_num >= db_job.max_attempts:
            db_job.status = "DEAD"
            logger.warning("Job %s moved to DEAD after %s attempts", db_job.id ,  attempt_num)
        else: 
            db_job.status = "FAILED"
            db_job.next_run_at = datetime.now(timezone.utc) + compute_backoff(attempt_num)
            logger.warning(
                "Job %s failed (HTTPS %s); rety %s/%s scheduled at %s.",
                db_job.id,
                http_status,
                attempt_num,
                db_job.max_attempts,
                db_job.next_run_at.isoformat(),
            )

        log_entry = DeliveryLog(
            job_id=db_job.id,
            attempt_number=attempt_num,
            http_status=http_status,
            latency_ms=latency_ms,
            response_body=response_text,
            error_message=error_message,
        )
        db.add(log_entry)
        await db.commit()

async def run_worker() -> None: 
    """Main polling loop for the Chronos background delivery worker."""
    logger.info("Chronos worker started. Polling every %.1fs...", POLL_INTERVAL_SECONDS)
    async with httpx.AsyncClient() as client:
        while True:
            try:
                jobs = await claim_due_jobs()
                if jobs:
                    await asyncio.gather(*(deliver_job(client, job) for job in jobs))
                else: 
                    await asyncio.sleep(POLL_INTERVAL_SECONDS)
            except Exception:
                logger.exception("Unexpected error in worker loop")
                await asyncio.sleep(POLL_INTERVAL_SECONDS)

if __name__ == "__main__":
    asyncio.run(run_worker())
    
