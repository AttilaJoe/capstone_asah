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

    # TEMPORARY DIAGNOSTIC: inspect the exact DB connection used for auth.
    db_state = db.execute(
        text("""
            SELECT
                pg_backend_pid() AS backend_pid,
                current_setting('search_path') AS search_path,
                current_schemas(true) AS current_schemas,
                to_regclass('users')::text AS users_table,
                to_regclass('app.users')::text AS app_users_table
        """)
    ).mappings().one()
    print(f"[AUTH DB DIAGNOSTIC] {dict(db_state)}", flush=True)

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
