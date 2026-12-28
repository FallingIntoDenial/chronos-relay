# Chronos Relay 

![CI](https://github.com/<YOUR_GITHUB_USERNAME>/chronos-relay/actions/workflows/ci.yml/badge.svg)

An asynchronous distributed job scheduler and webhook delivery engine built with **FastAPI**, **SQLAlchemy 2.0 (async)**, and **PostgreSQL**.

## Architecture & Core Features
flowchart LR
    Client[Client / Caller] -->|"POST /api/v1/jobs (X-API-Key)"| API[FastAPI API]
    API -->|Persist Job| DB[(PostgreSQL 16)]
    Worker[Async Worker] -->|SELECT ... FOR UPDATE SKIP LOCKED| DB
    Worker -->|"HTTP POST (X-Chronos-Signature)"| Target[Target Webhook]
    Worker -->|Retry w/ Backoff or DEAD| DB
    Client -->|"POST /api/v1/jobs/{job_id}/retry?force=true"| API

- **Concurrent Worker Polling:** Uses PostgreSQL `SELECT ... FOR UPDATE SKIP LOCKED` so multiple worker instances claim due jobs without race conditions or duplicate deliveries.
- **Cryptographic Webhook Signing:** Signs every outbound payload with HMAC-SHA256 ('X-Chronos-Signature: sha256=<hex>') using per-endpoint secrets so receivers can verify authenticity.
- **Resilient Retries & Dead-Letter Queue (DLQ):** Retries failed deliveries (`5xx`. `429`, timeouts) with exponential backoff plus randomized jitter before transitioning exhausted jobs to 'DEAD'.
- **Idempotent Ingestion & Replay:** Enforces '(endpoint_id, idempotency_key)' uniqueness on 'POST /api/v1/jobs', exposes full attempt history via 'GET /api/v1/jobs/{job_id}/logs', and supports explicit DLQ replay via 'POST /api/v1/jobs/{job_id}/retry?force=true'.
- **Dual Authentication:** JWT Bearer tokens ('HTTPBearer') for dashboard/endpoint management and SHA-256 hashed API keys ('X-API-Key') for programmatic job ingestion.

## Quickstart (Docker Compose)
1. Copy '.env.example' to '.env' and fill in your PostgreSQL connection string and 'JWT_SECRET_KEY': 
```bash
cp .env.example .env
```
*(Make sure `DATABASE_URL` and `JWT_SECRET_KEY` are set.)*

2. Start the API, worker, and PostgreSQL containers:
```bash
docker compose up --build -d
```

3. Open Swagger UI to explore and test the API:
- **Swagger UI** `http://127.0.0.1:8000/docs`
- **Health check:** `http:/127.0.0.1:8000/health`

4. Tail structured JSON logs from the API and worker:
```bash
docker compose logs -f
```

##Local Development

```bash
# Install locked dependencies 
uv sync --frozen

# Apply database migration 
uv run alembic upgrade head 

# Run the API with hot reload 
uv run uvicorn app app.main:app --reload 
```

## Testing & CI 

Every push and pull request runs through **Github Actions** (`.github/workflows/ci.yml`) against a clean **PostgreSQL 16** service contianer:

1 **Linting & Formatting:** Runs **Ruff** (`ruff check` and `ruff format --check`) to enforce code quality and style consistency.
2 **Database Migrations:** Applies **Alembic** migrations from scratch (`alembic upgrade head`) to verify schema integrity.
3 **Async Integration & Reliablity** Executes the **`pytest`** suite (`pytest-asyncio` + `respx`), including:
    - **Idempotent Job Ingestion:** Confirms duplicate `(endpoint_id, idempotency_key)` to `POST /api/v1/jobs` return the existing job instead of creating duplicates.
    - **HMAC-SHA256 Signing:** Verifies outbound webhook deliveries include a valid `X-Chronos-Signature: sha256=<hex>` header matching the endpoint's signing secret.
    - **Concurrency (`SKIP LOCKED`):** Verifies two workers polling simultaneously never double-claim the same due job .
    - **Exponential Backoff & DLQ Exhaustion:** Simulates consecutive `5xx` responses to confirm retry scheduling and transition to `DEAD` after `max_attempts`.
    - **Replay & Retry Guards:** Ensures active or succeeded jobs are rejected on retry unless explicitly forced via `POST /api/v1/jobs/{job_id}/retry?force=true`, while allowing `DEAD` jobs to replay.

Run the same checks locally 

```bash
# Run the test suite
uv run pytest -v 

# Run linting and formatting checks 
uv run ruff check . 
uv run ruff format --check .
```

