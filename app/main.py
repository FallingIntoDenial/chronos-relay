from fastapi import FastAPI

from app.api.v1.auth import router as auth_router
from app.api.v1.endpoints import router as endpoints_router
from app.api.v1.jobs import router as jobs_router

app = FastAPI(
    title="Chronos Relay",
    description="Distributed job scheduler and webhook relay service",
    version="0.1.0",
)

app.include_router(auth_router, prefix="/api/v1")
app.include_router(endpoints_router, prefix="/api/v1" )
app.include_router(jobs_router, prefix="/api/v1")

@app.get("/health", tags=["System"])
async def health_check() -> dict[str, str]:
    return {"status": "ok"}

