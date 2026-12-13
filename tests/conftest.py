from collections.abc import AsyncGenerator
import uuid 

from httpx import ASGITransport, AsyncClient
import pytest 
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.pool import NullPool

from app.api.deps import get_db
from app.core.config import settings
from app.main import app

test_engine = create_async_engine(
    settings.DATABASE_URL,
    poolclass=NullPool,
    connect_args={"timeout": 30},
)

@pytest.fixture
async def db_session() -> AsyncGenerator[AsyncSession, None]:
    """Provide an isolated transactional AsyncSession using NullPool"""
    async with test_engine.connect() as conn:
        trans = await conn.begin()
        session = AsyncSession(bind=conn, expire_on_commit=False)
        try:
            yield session
        finally:
            await session.close()
            await trans.rollback()
            

@pytest.fixture
async def client(db_session: AsyncSession) -> AsyncGenerator[AsyncClient, None]:
    """Provide an async FastAPI test client wired to the rolled-back session"""
    async def override_get_db() -> AsyncGenerator[AsyncSession, None]:
        yield db_session

    app.dependency_overrides[get_db] = override_get_db
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        yield ac
    app.dependency_overrides.clear()

@pytest.fixture
async def auth_context(client: AsyncClient) -> dict[str, str]:
    """Register an isolated test user, obtain a JWT, and mint an X-API-Key."""
    unique_email =  f"test_{uuid.uuid4().hex[:8]}@chronos.dev"
    password = "TestPassword123!"

    reg_resp = await client.post(
        "/api/v1/auth/register",
        json={"email": unique_email, "password": password},
    )
    assert reg_resp.status_code in (200, 201), reg_resp.text

    login_resp = await client.post(
        "/api/v1/auth/login",
        json={"email": unique_email, "password": password},
    )
    assert login_resp.status_code == 200, login_resp.text
    token = login_resp.json()["access_token"]

    key_resp = await client.post(
        "/api/v1/auth/api-key",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert key_resp.status_code == 200, key_resp.text
    api_key = key_resp.json()["api_key"]

    return {"token": token, "api_key": api_key, "email": unique_email}