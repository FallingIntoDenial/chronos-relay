import hashlib, hmac, json
from unittest.mock import patch 

import httpx, pytest, respx
from sqlalchemy import select 
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models.chronos import Job
from app.worker.engine import deliver_job


async def _create_endpoint(client: httpx.AsyncClient, token: str, target_url: str ) -> dict:
    resp =  await client.post(
        "/api/v1/endpoints",
        headers={"Authorization": f"Bearer {token}"},
        json={"target_url": target_url, "name": "Pytest Receiver"},
    )
    assert resp.status_code in (200, 201), resp.text
    return resp.json()

async def test_job_injestion_idempotency(
        client: httpx.AsyncClient,
        auth_context: dict[str, str],
) -> None:  
    endpoint = await _create_endpoint(
        client, auth_context["token"], "https://receiver.example.test/webhook"
    )
    headers = {"X-API-Key": auth_context["api_key"]}
    body = {
        "endpoint_id": endpoint["id"],
        "payload": {"event": "order.created", "order_id": 42 },
        "idempotency_key": "idem_test_001", 
    }

    first = await client.post("/api/v1/jobs", headers=headers, json=body)
    assert first.status_code == 202
    job_id = first.json()["id"]

    second = await client.post("/api/v1/jobs", headers=headers, json=body)
    assert second.status_code == 200
    assert second.json()["id"] == job_id

@respx.mock
async def test_worker_delivers_with_valid_hmac_signature(
    client: httpx.AsyncClient,
    db_session: AsyncSession,
    auth_context: dict[str, str],
) -> None:
    target_url = "https://receiver.example.test/hooks"
    endpoint = await _create_endpoint(client, auth_context["token"], target_url)

    ingest = await client.post(
        "/api/v1/jobs",
        headers={"X-API-Key": auth_context["api_key"]},
        json={
            "endpoint_id": endpoint["id"],
            "payload": {"event": "invoice.paid", "amount": 9900},
            "scheduled_at": None,
            "idempotency_key": "idem_hmac_001",
        },
    )
    assert ingest.status_code == 202
    job_id = ingest.json()["id"]

    captured_request: dict[str, str] = {}

    def capture_handler(request: httpx.Request) -> httpx.Response:
        captured_request["signature"] = request.headers["X-Chronos-Signature"]
        captured_request["timestamp"] = request.headers["X-Chronos-Timestamp"]
        captured_request["body"] = request.content.decode("utf-8")
        return httpx.Response(200, json={"ok": True})

    respx.post(target_url).mock(side_effect=capture_handler)

    job  = await db_session.scalar(
        select(Job).options(selectinload(Job.endpoint)).where(Job.id == job_id)
    ) 
    assert job is not None 

    #Point deliver_job's internal session factory at our test session
    class _TestSessionCtx:
        async def __aenter__(self) -> AsyncSession:
            return db_session

        async def __aexit__(self, *args: object) -> None:
            pass 

    with patch("app.worker.engine.AsyncSessionLocal", return_value=_TestSessionCtx()):
        async with httpx.AsyncClient() as http_client:
            await deliver_job(http_client, job)

    #Verify HMAC-SHA256 signature independently 
    signed_content = f"{captured_request['timestamp']}.{captured_request['body']}".encode("utf-8")
    expected_digest = hmac.new(
        endpoint["signing_secret"].encode("utf-8"),
        signed_content,
        hashlib.sha256,
    ).hexdigest()
    assert captured_request["signature"] == f"t={captured_request['timestamp']},v1={expected_digest}"

    await db_session.refresh(job)
    assert job.status == "SUCCEEDED"
    assert job.attempt_count == 1

@respx.mock
async def test_retry_guard_blocks_succeeded_unless_forced(
    client: httpx.AsyncClient,
    db_session: AsyncSession,
    auth_context: dict[str, str],
) -> None:
    target_url = "https://receiver.example.test/replay"
    endpoint = await _create_endpoint(client, auth_context["token"], target_url)
    headers = {"X-API-Key": auth_context["api_key"]}

    ingest = await client.post(
        "/api/v1/jobs",
        headers=headers,
        json={
            "endpoint_id": endpoint["id"],
            "payload": {"event": "user.upgraded"},
            "idempotency_key": "idem_replay_001",
        },
    )
    job_id = ingest.json()["id"]

    job = await db_session.scalar(select(Job).where(Job.id == job_id))
    assert job is not None
    job.status = "SUCCEEDED"
    job.attempt_count = 1 
    await db_session.commit()

    blocked = await client.post(f"/api/v1/jobs/{job_id}/retry", headers=headers)
    assert blocked.status_code == 409

    forced = await client.post(f"/api/v1/jobs/{job_id}/retry?force=true", headers=headers)
    assert forced.status_code == 202
    assert forced.json()["status"] == "PENDING"
    assert forced.json()["attempt_count"] == 0 
