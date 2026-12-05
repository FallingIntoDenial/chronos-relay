from datetime import datetime
from typing import Any
import uuid
from uuid import UUID 

from pydantic import BaseModel, ConfigDict, Field

class JobCreate(BaseModel):
    endpoint_id: uuid.UUID
    payload: dict[str, Any] = Field(
        examples=[{"event": "invoice.paid", "amount": 4900, "currency" : "sgd"}]
    )
    scheduled_at: datetime | None = Field(
        default=None,
        description="Optional ISO-8601 UTC timestamp for delayed execution. Defaults to immediate delivery.",
    )
    idempotency_key: str | None = Field(default=None, max_length=128)

class JobResponse(BaseModel):
    id: uuid.UUID
    endpoint_id: uuid.UUID  
    payload: dict[str, Any]
    status: str
    attempt_count: int 
    max_attempts: int
    next_run_at: datetime
    idempotency_key: str | None
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)

class DeliveryLogResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    job_id: UUID 
    attempt_number: int
    http_status: int | None = None 
    latency_ms: int | None = None 
    response_body: str | None = None 
    error_message: str | None = None 
    attempted_at: datetime 

    