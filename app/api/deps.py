import uuid

import jwt
from fastapi import Depends, HTTPException, Security, status
from fastapi.security import APIKeyHeader, HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.database import get_db
from app.core.security import hash_api_key
from app.models.chronos import User

bearer_scheme = HTTPBearer(auto_error=False)
api_key_header = APIKeyHeader(name="X-API-Key", auto_error=False)


async def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Security(bearer_scheme),
    db: AsyncSession = Depends(get_db),
) -> User:

    if credentials is None or credentials.scheme.lower() != "bearer":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing or invalid bearer token.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    try:
        payload = jwt.decode(
            credentials.credentials,
            settings.JWT_SECRET_KEY,
            algorithms=[settings.JWT_ALGORITHM],
        )
        user_id_str: str | None = payload.get("sub")
        if user_id_str is None:
            raise ValueError("Missing subject claim")
        user_id = uuid.UUID(user_id_str)
    except (jwt.PyJWTError, ValueError):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Could not validate credentials.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    user = await db.scalar(select(User).where(User.id == user_id))
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User no longer exists",
            headers={"WWW-Authenticate": "Bearer"},
        )

    return user


async def get_api_key_user(
    raw_api_key: str | None = Security(api_key_header),
    db: AsyncSession = Depends(get_db),
) -> User:
    """Validate an X-API-Key header by comparing its SHA-256 hash in Postgres."""
    if not raw_api_key or not raw_api_key.startswith("chr_live_"):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing or malformed X-API-Key header,",
        )

    hashed_key = hash_api_key(raw_api_key)
    user = await db.scalar(select(User).where(User.api_key_hash == hashed_key))
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid API key.",
        )

    return user

async def get_authenticated_user(
        credentials: HTTPAuthorizationCredentials | None = Security(bearer_scheme),
        raw_api_key: str | None = Security(api_key_header),
        db: AsyncSession = Depends(get_db),
) -> User:
    """Authenticate via either JWT Bearer Token pr X-API-Key Header."""
    if credentials is not None:
        return await get_current_user(credentials=credentials, db=db)

    if raw_api_key is not None:
        return await get_api_key_user(raw_api_key=raw_api_key, db=db)

    raise HTTPException(
        status_code = status.HTTP_401_UNAUTHORIZED,
        details ="Authentication required : provide a Bearer Token or X-API-Key.",
        headers={"WWW-Authenicate": "Bearer"},
    )