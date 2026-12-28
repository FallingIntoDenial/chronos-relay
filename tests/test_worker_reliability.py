import asyncio
from datetime import datetime, timedelta, timezone 
import pytest
import respx
import httpx
import uuid     

from app.worker.engine import claim_due_jobs, deliver_job
from app.core.database import AsyncSessionLocal
from sqlalchemy import delete
from app.models.chronos import Job, Endpoint, User 
from app.api.deps import get_api_key_user
from app.main import app 


@pytest.mark.asyncio
async def test_concurrent_workers_do_not_double_claim(db_session, test_endpoint, make_job):
    user_id = uuid.uuid4()
    endpoint_id = uuid.uuid4()
    due_job_id = uuid.uuid4()

    async with AsyncSessionLocal() as db:
        user = User(
            id=user_id,
            email=f"test-{uuid.uuid4().hex[:8]}@example.com",
            password_hash="fake-hashed-password",
        )
        endpoint = Endpoint(
            id=endpoint_id,
            user_id=user_id,
            name="Test Endpoint",
            target_url="https://example.com/webhook",
            signing_secret="whsec_test_secret",
        )
        due_job = Job(
            id=due_job_id,
            endpoint_id=endpoint_id,
            status="PENDING",
            payload={"event": "test.ping"},
            attempt_count=0,
            max_attempts=3,
            next_run_at=datetime.now(timezone.utc) - timedelta(seconds=5),
        )
        db.add_all([user, endpoint, due_job])
        await db.commit()



    # Simulate two workers polling simulatenously 
    try:
        batch_a, batch_b = await asyncio.gather(
            claim_due_jobs(session_factory=AsyncSessionLocal),
            claim_due_jobs(session_factory=AsyncSessionLocal),
        )

        claimed_ids = [j.id for j in batch_a] + [j.id for j in batch_b]
        assert claimed_ids.count(due_job.id) == 1
    finally:
        async with AsyncSessionLocal() as db:
            await db.execute(delete(Job).where(Job.id == due_job.id))
            await db.execute(delete(Endpoint).where(Endpoint.id == due_job.endpoint_id))
            await db.execute(delete(User).where(User.id == user.id))
            await db.commit()

@pytest.mark.asyncio 
async def test_backoff_dlq_exhaustion(db_session, test_endpoint, make_job):
    job = await make_job(
        endpoint_id=test_endpoint.id,
        status="RUNNING",
        attempt_count=0,
        max_attempts=2,
        next_run_at=datetime.now(timezone.utc) - timedelta(seconds=1),
    )

    with respx.mock(assert_all_called=True) as mock_router:
        mock_router.post(test_endpoint.target_url).mock(
            return_value=httpx.Response(500, text="Internal Server Error")
        )

        async with httpx.AsyncClient() as client:
            #Attempt 1 -> FAILED with future next_run_at
            before_attempt = datetime.now(timezone.utc)
            await deliver_job(client, job, session=db_session)

            await db_session.refresh(job)
            assert job.status == "FAILED"
            assert job.attempt_count == 1
            assert job.next_run_at > before_attempt

            # Attempt 2 (final) -> DEAD (moved to DLQ)
            await deliver_job(client, job, session=db_session)

            await db_session.refresh(job)
            assert job.status == "DEAD"
            assert job.attempt_count == 2 

@pytest.mark.asyncio
async def test_dlq_replay_allows_dead_and_rejects_other_statuses(
    async_client, test_user, test_endpoint, make_job
):
    app.dependency_overrides[get_api_key_user] = lambda : test_user
    try:
        dead_job = await make_job(endpoint_id=test_endpoint.id, status="DEAD", attempt_count=3)
        succeeded_job = await make_job(endpoint_id=test_endpoint.id, status="SUCCEEDED", attempt_count=1)

        #Replaying a DEAD job succeeds
        resp_ok = await async_client.post(
            f"/api/v1/jobs/{dead_job.id}/retry",
            
        )
        assert resp_ok.status_code == 202

        #Replaying a SUCCEEDED job is rejected
        resp_conflict = await async_client.post(
            f"/api/v1/jobs/{succeeded_job.id}/retry",
            
        )
        assert resp_conflict.status_code == 409
    finally:
        app.dependency_overrides.pop(get_api_key_user, None)