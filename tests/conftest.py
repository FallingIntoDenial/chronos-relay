from collections.abc import AsyncGenerator
from datetime import datetime, timezone, timedelta
import uuid 

from httpx import ASGITransport, AsyncClient
import pytest 
import pytest_asyncio
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.pool import NullPool

from app.core.database import get_db
from app.core.config import settings
from app.main import app
from app.models import Endpoint, Job, User
from app.core.security import create_access_token
from app.worker import engine 
from app.core.database import AsyncSessionLocal 


test_engine = create_async_engine(
    settings.DATABASE_URL,
    poolclass=NullPool,
    connect_args={"timeout": 30},
)

@pytest.fixture
def auth_header(test_user) -> dict[str, str]:
    token = create_access_token(subject=str(test_user.id))
    return {"Authorization": f"Bearer {token}"}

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

@pytest_asyncio.fixture
async def async_client(db_session):
    async def override_get_db():
        yield db_session

    app.dependency_overrides[get_db] = override_get_db
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        yield client
    app.dependency_overrides.clear()
    
@pytest_asyncio.fixture
async def test_endpoint(db_session, test_user):
    endpoint = Endpoint(
        id = uuid.uuid4(),
        user_id=test_user.id,
        name="Test Endpoint",
        target_url="https://example.com/webhook",
        signing_secret="whsec_test_secret",
        # add any other required non-nullable fields (e.g user_id, project_id)
    )
    db_session.add(endpoint)
    await db_session.commit()
    await db_session.refresh(endpoint)
    return endpoint 

@pytest_asyncio.fixture
async def make_job(db_session):
    async def _make_job(
            *,
            endpoint_id,
            status: str = "PENDING",
            payload: dict | None = None ,
            attempt_count: int = 0,
            max_attempts: int = 3,
            next_run_at: datetime | None = None, 
    ) -> Job:
        job = Job(
            id=uuid.uuid4(),
            endpoint_id=endpoint_id,
            status=status,
            payload=payload or {"event": "test_ping"},
            attempt_count=attempt_count,
            max_attempts=max_attempts,
            next_run_at=next_run_at or (datetime.now(timezone.utc) - timedelta(seconds=1)),
        )
        db_session.add(job)
        await db_session.commit()
        await db_session.refresh(job)
        return job 
    return _make_job

@pytest_asyncio.fixture
async def test_user(db_session):
    user = User(
        id=uuid.uuid4(),
        email=f"test-{uuid.uuid4().hex[:8]}@example.com",
        password_hash="fake-hashed-password",
    )
    db_session.add(user)
    await db_session.commit()
    await db_session.refresh(user)
    return user
