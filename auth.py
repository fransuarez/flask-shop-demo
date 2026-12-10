import os
import jwt
from datetime import datetime, timedelta, timezone
from functools import wraps
from flask import request, jsonify


# Secret key for JWT signing (in production, use env var)
JWT_SECRET = os.environ.get("JWT_SECRET", "poc-jwt-secret-change-me")
JWT_ALGORITHM = "HS256"
JWT_EXP_DELTA = timedelta(hours=1)

# Demo users: username -> (password, role)
USERS = {
    "admin": ("admin123", "admin"),
    "user": ("user123", "user"),
}


def create_token(username: str, role: str) -> str:
    payload = {
        "sub": username,
        "role": role,
        "iat": datetime.now(timezone.utc),
        "exp": datetime.now(timezone.utc) + JWT_EXP_DELTA,
    }
    return jwt.encode(payload, JWT_SECRET, algorithm=JWT_ALGORITHM)


def decode_token(token: str) -> dict:
    return jwt.decode(token, JWT_SECRET, algorithms=[JWT_ALGORITHM])


def get_token_from_header() -> str | None:
    auth = request.headers.get("Authorization", "")
    if auth.startswith("Bearer "):
        return auth[7:]
    return None


def require_role(*allowed_roles):
    def decorator(f):
        @wraps(f)
        def wrapped(*args, **kwargs):
            token = get_token_from_header()
            if not token:
                return jsonify({"error": "Missing token"}), 401
            try:
                payload = decode_token(token)
            except jwt.ExpiredSignatureError:
                return jsonify({"error": "Token expired"}), 401
            except jwt.InvalidTokenError:
                return jsonify({"error": "Invalid token"}), 401
            
            if payload.get("role") not in allowed_roles:
                return jsonify({"error": "Forbidden"}), 403
            
            # Attach user info to request for convenience
            request.user = payload
            return f(*args, **kwargs)
        return wrapped
    return decorator