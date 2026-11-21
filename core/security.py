from datetime import datetime, timedelta, timezone
from typing import Any, Optional
import hmac
import uuid

import bcrypt
import jwt

from core.config import settings

SENSITIVE_KEYS = (
    "password",
    "password_hash",
    "contrasena",
    "token",
    "access_token",
    "refresh_token",
    "secret",
    "authorization",
    "jwt",
    "device_ws_token",
)


def hash_password(plain_password: str) -> str:
    raw = plain_password.encode("utf-8")
    if len(raw) > 72:
        raise ValueError("La contraseña excede el límite de 72 bytes de bcrypt.")
    salt = bcrypt.gensalt(rounds=12)
    return bcrypt.hashpw(raw, salt).decode("utf-8")


def verify_password(plain_password: str, password_hash: str) -> bool:
    if not plain_password or not password_hash:
        return False
    try:
        return bcrypt.checkpw(
            plain_password.encode("utf-8"),
            password_hash.encode("utf-8"),
        )
    except (ValueError, TypeError):
        return False


def create_access_token(
    *,
    id_usuario: int,
    rol: str,
    token_version: int,
    extra_claims: Optional[dict[str, Any]] = None,
    expires_seconds: Optional[int] = None,
) -> tuple[str, str, datetime]:
    now = datetime.now(timezone.utc)
    delta = (
        timedelta(seconds=expires_seconds)
        if expires_seconds is not None
        else timedelta(minutes=settings.JWT_ACCESS_EXPIRE_MINUTES)
    )
    exp = now + delta
    jti = str(uuid.uuid4())
    payload: dict[str, Any] = {
        "sub": str(id_usuario),
        "rol": rol,
        "tv": int(token_version),
        "jti": jti,
        "type": "ACCESS",
        "iat": int(now.timestamp()),
        "exp": int(exp.timestamp()),
    }
    if extra_claims:
        payload.update(extra_claims)
    token = jwt.encode(payload, settings.JWT_SECRET_KEY, algorithm=settings.JWT_ALGORITHM)
    return token, jti, exp


def create_refresh_token(
    *,
    id_usuario: int,
    rol: str,
    token_version: int,
) -> tuple[str, str, datetime]:
    now = datetime.now(timezone.utc)
    exp = now + timedelta(days=settings.JWT_REFRESH_EXPIRE_DAYS)
    jti = str(uuid.uuid4())
    payload: dict[str, Any] = {
        "sub": str(id_usuario),
        "rol": rol,
        "tv": int(token_version),
        "jti": jti,
        "type": "REFRESH",
        "iat": int(now.timestamp()),
        "exp": int(exp.timestamp()),
    }
    token = jwt.encode(payload, settings.JWT_SECRET_KEY, algorithm=settings.JWT_ALGORITHM)
    return token, jti, exp


def decode_token(token: str) -> dict[str, Any]:
    return jwt.decode(
        token,
        settings.JWT_SECRET_KEY,
        algorithms=[settings.JWT_ALGORITHM],
        options={"require": ["sub", "rol", "jti", "tv", "type", "exp"]},
    )


def verify_device_ws_token(candidate: Optional[str]) -> bool:
    expected = settings.DEVICE_WS_TOKEN
    if not expected or not candidate:
        return False
    return hmac.compare_digest(candidate, expected)


def sanitize_audit_detail(value: Any) -> Any:
    if isinstance(value, dict):
        sanitized: dict[str, Any] = {}
        for k, v in value.items():
            key_lower = str(k).lower()
            if any(s in key_lower for s in SENSITIVE_KEYS):
                sanitized[k] = "[REDACTED]"
            else:
                sanitized[k] = sanitize_audit_detail(v)
        return sanitized
    if isinstance(value, list):
        return [sanitize_audit_detail(item) for item in value]
    return value
