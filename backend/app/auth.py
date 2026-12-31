import hashlib
import hmac
import os
import secrets
from itsdangerous import URLSafeTimedSerializer, BadSignature, SignatureExpired
from fastapi import Request, HTTPException, Depends
from sqlalchemy.orm import Session
from .models import User

SECRET_KEY = os.getenv("SECRET_KEY", "dev-insecure-secret-change-me")
COOKIE_NAME = "plant_session"
COOKIE_MAX_AGE = 60 * 60 * 24 * 30  # 30 days
COOKIE_SECURE = os.getenv("COOKIE_SECURE", "false").lower() == "true"

serializer = URLSafeTimedSerializer(SECRET_KEY, salt="plant-session-v1")


def hash_password(password: str) -> str:
    salt = secrets.token_hex(16)
    digest = hashlib.scrypt(password.encode("utf-8"), salt=salt.encode("utf-8"), n=2**14, r=8, p=1)
    return f"{salt}${digest.hex()}"


def verify_password(password: str, stored_hash: str) -> bool:
    try:
        salt, expected_hex = stored_hash.split("$", 1)
    except ValueError:
        return False
    digest = hashlib.scrypt(password.encode("utf-8"), salt=salt.encode("utf-8"), n=2**14, r=8, p=1)
    return hmac.compare_digest(digest.hex(), expected_hex)


def create_session_token(user_id: int) -> str:
    return serializer.dumps({"uid": user_id})


def decode_session_token(token: str) -> int | None:
    try:
        data = serializer.loads(token, max_age=COOKIE_MAX_AGE)
        return int(data["uid"])
    except (BadSignature, SignatureExpired, KeyError, ValueError):
        return None


def make_current_user_dep(get_db):
    def get_current_user(request: Request, db: Session = Depends(get_db)) -> User:
        token = request.cookies.get(COOKIE_NAME)
        if not token:
            raise HTTPException(status_code=401, detail="Not authenticated")
        uid = decode_session_token(token)
        if uid is None:
            raise HTTPException(status_code=401, detail="Invalid or expired session")
        user = db.get(User, uid)
        if not user:
            raise HTTPException(status_code=401, detail="User not found")
        return user

    return get_current_user
