# Chronos Relay 

An asynchronous distributed job scheduler and webhook delivery engine built with **FastAPI**, **SQLAlchemy 2.0 (async)**, and **PostgreSQL**.

## Architecture & Core Features
- **Concurrent Worker Polling:** 'Uses PostgreSQL 'Select ... FOR UPDATE SKIP LOCKED' so multiple worker instances claim due jobs without race conditions or duplicate deliveries.
- **Cryptographic Webhook Signing:** Signs every outbound payload with HMAC-SHA256 ('X-Chronos-Signature: sha256=<hex>') using per-endpoint secrets so receivers can verify authenticity.
- **Resilient Retires & Dead-Letter Queue (DLQ):** Retries failed deliveries ('5xx'. '429', timeouts) with exponential backoff plus randomized jitter before transitioning exhausted jobs to 'DEAD'.
- **Idempotent Ingestion & Replay:** Enforces '(endpoint_id, idempotency_key)' uniqueness on 'POST /api/v1/jobs', exposes full attempt history via 'GET /api/v1/jobs/{job_id}/logs', and supports explicit DLQ replay via 'POST /api/v1/jobs/{job_id}/retry?force=true'.
- **Dual Authentication:** JWT Bearer tokens ('HTTPBearer') for dashboard/endpoint management and SHA-256 hashed API keys ('X-API-Key') for programmatic job ingestion.

## Quickstart (Docker Compose)
1. Copy '.env.example' to '.env' and fill in your PostgreSQL connection string and 'SECRET_KEY': 
'''bash
cp .env.example .env