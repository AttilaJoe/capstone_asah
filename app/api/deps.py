import jwt
from fastapi import Depends
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.responses import error
from fastapi import HTTPException

bearer = HTTPBearer(auto_error=False)


def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer),
    db: Session = Depends(get_db),
) -> dict:
    if credentials is None:
        raise HTTPException(
            status_code=401,
            detail=error("Sesi berakhir. Silakan masuk lagi.", "UNAUTHORIZED", None),
        )
    try:
        from app.core.security import decode_access_token
        payload = decode_access_token(credentials.credentials)
        user_id = int(payload["sub"])
    except (jwt.InvalidTokenError, KeyError, TypeError, ValueError):
        raise HTTPException(
            status_code=401,
            detail=error("Token tidak valid atau sudah kedaluwarsa.", "UNAUTHORIZED", None),
        )

    user = db.execute(
        text("SELECT id, username, full_name, is_active FROM users WHERE id = :id"),
        {"id": user_id},
    ).mappings().first()
    if not user or not user["is_active"]:
        raise HTTPException(
            status_code=401,
            detail=error("Akun tidak aktif atau tidak ditemukan.", "UNAUTHORIZED", None),
        )
    return dict(user)
