import asyncio
import json
import logging
import random
import signal
import sys
import time
from datetime import UTC, datetime, timedelta

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.orm import selectinload

from app.core.database import AsyncSessionLocal
from app.core.security import sign_webhook_payload
from app.models.chronos import DeliveryLog, Endpoint, Job

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
)
logger = logging.getLogger("chronos.worker")

POLL_INTERVAL_SECONDS = 2.0
BATCH_SIZE = 10
REQUEST_TIMEOUT_SECONDS = 10.0


def compute_backoff(attempt: int) -> timedelta:
    """Exponential backoff (2^attempt seconds) with up to 20% jitter"""
    base_seconds = 2**attempt
    jitter = random.uniform(0, 0.2 * base_seconds)
    return timedelta(seconds=base_seconds + jitter)


async def claim_due_jobs(
    batch_size: int = BATCH_SIZE,
    session_factory: async_sessionmaker[AsyncSession] = AsyncSessionLocal,
) -> list[Job]:
    """Atomically claim due PENDING/FAILED jobs using FOR UPDATE SKIP LOCKED."""
    now = datetime.now(UTC)
    async with session_factory() as db:
        stmt = (
            select(Job)
            .join(Endpoint, Job.endpoint_id == Endpoint.id)
            .options(selectinload(Job.endpoint))
            .where(
                Job.status.in_(["PENDING", "FAILED"]),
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


async def deliver_job(
    client: httpx.AsyncClient, job: Job, session: AsyncSession | None = None
) -> None:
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

    async def _record_outcome(db: AsyncSession) -> None:
        db_job = await db.scalar(select(Job).where(Job.id == job.id))
        if db_job is None:
            return

        db_job.attempt_count = attempt_num
        if succeeded:
            db_job.status = "SUCCEEDED"
            logger.info(
                "Job delivered sucessfully",
                extra={
                    "job_id": str(job.id),
                    "endpoint_id": str(job.endpoint.id),
                    "status": "SUCCEEDED",
                    "status_code": http_status,
                    "attempt": attempt_num,
                },
            )

        elif attempt_num >= db_job.max_attempts:
            db_job.status = "DEAD"
            logger.error(
                "Job exhausted many attempts and moved to DLQ",
                extra={
                    "job_id": str(db_job.id),
                    "endpoint_id": str(job.endpoint.id),
                    "status": "DEAD",
                    "status_code": http_status,
                    "attempt": attempt_num,
                    "error": error_message,
                },
            )

        else:
            db_job.status = "FAILED"
            db_job.next_run_at = datetime.now(UTC) + compute_backoff(attempt_num)
            logger.warning(
                "Job delivery failed; scheduled retry",
                extra={
                    "job_id": str(job.id),
                    "endpoint_id": str(job.endpoint.id),
                    "status": job.status,
                    "status_code": http_status,
                    "attempt": attempt_num,
                    "next_run_at": job.next_run_at.isoformat() if job.next_run_at else None,
                    "error": error_message,
                },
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

    if session is not None:
        await _record_outcome(session)
    else:
        async with AsyncSessionLocal() as db:
            await _record_outcome(db)


async def run_worker(poll_interval: float = 2.0) -> None:
    stop_event = asyncio.Event()

    """Main polling loop for the Chronos background delivery worker."""

    def _handler_shutdown(sig_name: str) -> None:
        logger.info(f"Received {sig_name}, finishing current cycle and shutting down")
        stop_event.set()

    loop = asyncio.get_running_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        try:
            loop.add_signal_handler(sig, _handler_shutdown, sig.name)
        except NotImplementedError:
            # Window fallback (ProactorEventLoop does not support add_signal_handler)
            signal.signal(
                sig, lambda s, _f, name=sig.name: loop.call_soon_threadsafe(_handler_shutdown, name)
            )

    logger.info("Chronos worker started. Polling every %.1fs...", POLL_INTERVAL_SECONDS)

    async with httpx.AsyncClient() as client:
        while not stop_event.is_set():
            try:
                jobs = await claim_due_jobs()
                if jobs:
                    await asyncio.gather(*(deliver_job(client, job) for job in jobs))
                    continue
            except Exception:
                logger.exception("Unexpected error in worker loop")
            try:
                await asyncio.wait_for(stop_event.wait(), timeout=POLL_INTERVAL_SECONDS)
            except TimeoutError:
                pass
    logger.info("Chronos worker shut down cleanly")


class JsonFormatter(logging.Formatter):
    """Format log records as single-line JSON for Docker/log aggregators."""

    def format(self, record: logging.LogRecord) -> str:
        log_entry = {
            "timestamp": datetime.now(UTC).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        # Attach optional structured context fields if provided via extra={}
        for field in (
            "job_id",
            "endpoint_id",
            "status",
            "status_code",
            "attempt",
            "next_run_at",
            "error",
        ):
            if hasattr(record, field):
                log_entry[field] = getattr(record, field)
        if record.exc_info:
            log_entry["exception"] = self.formatException(record.exc_info)
        return json.dumps(log_entry)


def configure_logging() -> logging.Logger:
    logger = logging.getLogger("chronos.worker")
    logger.setLevel(logging.INFO)
    if not logger.handlers:
        handler = logging.StreamHandler(sys.stdout)
        handler.setFormatter(JsonFormatter())
        logger.addHandler(handler)
    logger.propagate = False
    return logger


logger = configure_logging()

if __name__ == "__main__":
    asyncio.run(run_worker())
