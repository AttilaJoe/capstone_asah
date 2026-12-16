from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.core.database import get_db
from app.core.responses import error, success
from app.core.security import create_access_token, verify_password

router = APIRouter(prefix="/auth", tags=["Autentikasi"])


class LoginBody(BaseModel):
    username: str = Field(min_length=1, max_length=100)
    password: str = Field(min_length=1, max_length=256)


@router.post("/login")
def login(body: LoginBody, db: Session = Depends(get_db)):
    user = db.execute(
        text("""
            SELECT id, username, full_name, password_hash, is_active
            FROM users
            WHERE username = :username
            LIMIT 1
        """),
        {"username": body.username.strip()},
    ).mappings().first()

    if not user or not user["is_active"] or not verify_password(body.password, user["password_hash"]):
        raise HTTPException(
            status_code=401,
            detail=error("Username atau password salah.", "INVALID_CREDENTIALS", None),
        )

    token = create_access_token(int(user["id"]), user["username"])
    return success(
        "Login berhasil",
        {
            "user": {"id": int(user["id"]), "username": user["username"]},
            "access_token": token,
            "token_type": "bearer",
        },
    )


@router.post("/logout")
def logout(_: dict = Depends(get_current_user)):
    # JWT bersifat stateless; FE menghapus token dari sessionStorage saat logout.
    return success("Logout berhasil", None)


@router.get("/me")
def me(user: dict = Depends(get_current_user)):
    return success(
        "Data pengguna berhasil diambil",
        {"id": int(user["id"]), "username": user["username"]},
    )
