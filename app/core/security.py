from datetime import datetime, timedelta, timezone
import hashlib
import secrets
from typing import Any 
import hmac 

import jwt
from pwdlib import PasswordHash
from pwdlib.hashers.bcrypt import BcryptHasher

from app.core.config import settings

password_hash = PasswordHash((BcryptHasher(),))

def hash_password(password: str) -> str:
    """Hash a plain-text user password using bcrypt."""
    return password_hash.hash(password)

def verify_password(plain_password: str, hashed_password: str) -> bool:
    """Verify a plain-text password against its stored hash."""
    return password_hash.verify(plain_password, hashed_password)

def create_access_token(subject: str | Any, expires_delta: timedelta | None = None) -> str:
    """Generate a signed JWT access token for dashboard/API user sessions."""
    expire = datetime.now(timezone.utc) + (
        expires_delta or timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES)
    )
    payload = {"sub": str(subject), "exp": expire}
    return jwt.encode(payload, settings.JWT_SECRET_KEY, algorithm=settings.JWT_ALGORITHM)

def generate_api_key() -> tuple[str, str]:
    """Generate a new API key and its SHA-256 hash.
    
    Returns :
        (raw_api_key, hashed_api_key): Show raw_api_key to the user once; store only the hash.
    """
    raw_key = f"chr_live_{secrets.token_urlsafe(32)}"
    hashed_key = hash_api_key(raw_key)
    return raw_key, hashed_key

def hash_api_key(raw_key: str) ->  str:
    """Deterministically hash an incoming API key for database lookup."""
    return hashlib.sha256(raw_key.encode("utf-8")).hexdigest()
    
def sign_webhook_payload(secret: str, timestamp: int, raw_body: str) -> str: 
    """Compute an HMAC-SHA256, signature header value for an outgoing webhook."""
    signed_content = f"{timestamp}.{raw_body}".encode("utf-8")
    digest = hmac.new(
        secret.encode("utf-8"),
        signed_content,
        hashlib.sha256,
    ).hexdigest()
    return f"t={timestamp},v1={digest}"